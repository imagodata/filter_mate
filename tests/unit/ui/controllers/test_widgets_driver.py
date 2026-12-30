"""Shared layer subscriptions and independent widget hosts, without a QGIS process."""
import ast
import importlib
import logging
import sys
import types
from pathlib import Path
from unittest.mock import Mock

import pytest

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[4]
PKG = "fm_widgets_driver_test"


class Signal:
    def __init__(self, *args):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def disconnect(self, slot):
        self.slots.remove(slot)

    def emit(self, *args):
        for slot in list(self.slots):
            takes = getattr(slot, "takes", None)
            slot(*args[:takes if isinstance(takes, int) else len(args)])


def pyqtSlot(*types_):  # noqa: N802 - Qt name
    """A slot is given what it says that it takes, and no more."""
    return lambda slot: setattr(slot, "takes", len(types_)) or slot


class Object:
    def __init__(self, parent=None):
        pass


class Host:
    def __init__(self, name, rows):
        self.name, self.rows = name, rows
        self.visible = True
        self.changed, self.remove_requested = Signal(), Signal()
        self.set_widgets, self.set_error, self.set_value, self.set_bars = (Mock() for _ in range(4))
        self.report_error = Mock()
        self.save_widgets = Mock(side_effect=self.save)

    def save(self, rows):
        self.rows = rows

    def host_id(self):
        return self.name

    def widgets(self):
        return self.rows

    def in_view(self):
        return self.visible


@pytest.fixture
def env(monkeypatch):
    for suffix in ("", ".ui", ".ui.controllers", ".ui.widgets", ".core", ".adapters", ".adapters.agent"):
        package = types.ModuleType(PKG + suffix)
        package.__path__ = [str(ROOT.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(ROOT)]
        monkeypatch.setitem(sys.modules, package.__name__, package)
    qt = types.ModuleType("qgis.PyQt.QtCore")
    qt.QObject, qt.pyqtSignal, qt.pyqtSlot, qt.QTimer = Object, Signal, pyqtSlot, Mock(side_effect=lambda *_args: Mock(
        **{"interval.return_value": 300, "isActive.return_value": False}))
    qt.QCoreApplication = types.SimpleNamespace(translate=lambda context, text: text)
    monkeypatch.setitem(sys.modules, qt.__name__, qt)
    project = types.SimpleNamespace(layers={}, **{name: Signal() for name in (
        "cleared", "readProject", "layersAdded", "layersRemoved")})
    project.mapLayer = project.layers.get
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsProject", types.SimpleNamespace(instance=lambda: project))
    adapter = types.ModuleType(PKG + ".adapters.agent.agent_widgets")
    adapter.widget_layer = lambda row: project.layers.get(row.get("layer_id"))
    adapter.stat_value, adapter.chart_bars = Mock(return_value=4), Mock()
    adapter.filter_of = lambda layer: layer.subsetString()
    adapter.quote_field, adapter.quote_value = lambda text: '"' + text + '"', repr
    adapter.value_quoter = lambda layer: adapter.quote_value
    monkeypatch.setitem(sys.modules, adapter.__name__, adapter)
    controls = types.ModuleType(PKG + ".ui.widgets.row_controls")
    controls.number_text = str
    monkeypatch.setitem(sys.modules, controls.__name__, controls)
    # Each test owns its actual driver module and pure model (no mock registry).
    for name in list(sys.modules):
        if name.startswith(PKG + ".core.") or name == PKG + ".ui.controllers.widgets_driver":
            monkeypatch.delitem(sys.modules, name)
    module = importlib.import_module(PKG + ".ui.controllers.widgets_driver")
    model = importlib.import_module(PKG + ".core.agent.widgets")
    driver = module.WidgetsDriver(Object())
    layer = types.SimpleNamespace(id=lambda: "L", subsetString=lambda: "", providerType=lambda: "memory", **{
        name: Signal() for name in ("subsetStringChanged",) + driver.CHANGES + (
            "dataChanged", "updatedFields", "geometryChanged")})
    layer.fields = lambda: types.SimpleNamespace(lookupField=lambda name: 0, fieldOrigin=lambda index: 1)
    project.layers["L"] = layer
    row = model.make([], "range", "L", "layer", "", field="n", minimum=0, maximum=10)
    adapter.range_reading = Mock(return_value=model.read_range([1, 2, 9], 0, 10))
    adapter.other_filters = lambda row, subset=None: ""
    adapter.filters_now = lambda row: False
    return types.SimpleNamespace(driver=driver, layer=layer, project=project, adapter=adapter, row=row,
                                 module=module, model=model)


def test_a_layer_two_hosts_show_is_followed_once_and_left_with_the_last(env):
    driver, signal = env.driver, env.layer.subsetStringChanged
    driver.add_host(Host("module_m1", [env.row]))
    driver.add_host(Host("module", [env.row]))
    assert len(signal.slots) == 1
    driver.remove_host("module_m1")
    assert len(signal.slots) == 1
    driver.remove_host("module")
    assert signal.slots == []


def test_a_host_owns_its_edits_the_driver_filters_and_saves_nothing(env):
    host = Host("module", [env.row])
    env.driver.add_host(host)
    host.changed.emit(dict(env.row, low=5))
    host.remove_requested.emit(env.row["id"])
    host.save_widgets.assert_not_called()
    assert host.rows == [env.row] and not hasattr(env.driver, "_public_api")


def test_external_filter_changes_reread_and_emit_layer_id_without_touching_the_widgets(env):
    row = dict(env.row, low=5)
    module = Host("module", [row])
    env.driver.add_host(module)
    changed = Mock()
    env.driver.layer_changed.connect(changed)
    env.layer.subsetStringChanged.emit()
    assert module.rows == [row]
    module.save_widgets.assert_not_called()
    changed.assert_called_once_with("L")


def test_hidden_host_is_not_read_and_resumes_when_shown(env):
    host = Host("module", [env.row])
    host.visible = False
    env.driver.add_host(host)
    env.driver.refresh_stats()
    env.adapter.range_reading.assert_not_called()
    host.visible = True
    env.driver.host_shown("module")
    env.driver.refresh_stats()
    env.adapter.range_reading.assert_called_once()
    host.set_bars.assert_called_once()


def test_a_panel_scrolled_in_view_is_read_when_it_waited(env):
    """The sections listed one above the other scroll as one page: a panel open below it gets no ``Show``."""
    host = Host("module", [env.row])
    host.visible = False
    env.driver.add_host(host)
    env.driver.refresh_stats()  # it waits
    env.driver._stat_timer.start.reset_mock()
    env.driver.hosts_scrolled()
    env.driver._stat_timer.start.assert_not_called()  # not seen yet
    host.visible = True
    env.driver.hosts_scrolled()
    env.driver._stat_timer.start.assert_called_once_with(300)
    env.driver.refresh_stats()
    env.driver._stat_timer.start.reset_mock()
    env.driver.hosts_scrolled()
    env.driver._stat_timer.start.assert_not_called()  # nothing waits


def test_shared_readings_and_host_local_open_ranges(env):
    first, second = Host("first", [env.row]), Host("second", [env.row])
    env.driver.add_host(first)
    env.driver.add_host(second)
    env.driver.refresh_stats()
    env.adapter.range_reading.assert_called_once()
    assert set(env.driver._opened) == {("first", "w1"), ("second", "w1")}
    env.driver.remove_host("first")
    assert set(env.driver._opened) == {("second", "w1")}
    env.layer.featureAdded.emit(42)
    env.driver.refresh_stats()
    assert env.adapter.range_reading.call_count == 2


def test_a_summary_is_read_once_for_its_hosts_and_again_after_a_change_of_its_layer(env):
    from core.modules import kinds
    row = kinds.get("summary").make(dict(id="m1.w2", kind="summary", layer_id="L", layer_name="layer", title="",
                                         field="n"), statistics=["mean"], scope="layer")
    reading = dict(type="number", statistics=dict(mean=2.5), features=4, reason="")
    env.adapter.summary_statistics = Mock(return_value=reading)
    first, second, older = Host("first", [row]), Host("second", [row]), Host("older", [row])
    first.set_statistics, second.set_statistics = Mock(), Mock()
    for host in (first, second, older):  # older: a host of before, without a table of statistics
        env.driver.add_host(host)
    env.driver.refresh_stats()
    env.driver.refresh_stats()
    env.adapter.summary_statistics.assert_called_once()
    first.set_statistics.assert_called_with("m1.w2", dict(reading=reading, note=""))
    assert second.set_statistics.call_args == first.set_statistics.call_args
    env.layer.dataChanged.emit()
    env.driver.refresh_stats()
    assert env.adapter.summary_statistics.call_count == 2


def test_replacing_a_layer_with_the_same_id_disconnects_and_discards_its_readings(env):
    env.driver.add_host(Host("module", [env.row]))
    env.driver.refresh_stats()
    old = env.layer
    replacement = types.SimpleNamespace(id=lambda: "L", subsetString=lambda: "", **{
        name: Signal() for name in ("subsetStringChanged",) + env.driver.CHANGES})
    replacement.fields = env.layer.fields
    env.project.layers["L"] = replacement
    env.project.layersAdded.emit([replacement])
    env.driver.refresh_stats()
    assert old.subsetStringChanged.slots == []
    assert len(replacement.subsetStringChanged.slots) == 1
    assert env.adapter.range_reading.call_count == 2


def test_a_deleted_layer_is_not_disconnected_through_its_cached_bound_signals(env):
    class Layer:
        deleted = False

        def id(self):
            return "L"

        def __getattribute__(self, name):
            if name in ("subsetStringChanged",) + env.driver.CHANGES and self.deleted:
                raise RuntimeError("wrapped C/C++ object has been deleted")
            return object.__getattribute__(self, name)

    layer = Layer()
    signals = []
    for name in ("subsetStringChanged",) + env.driver.CHANGES:
        signal = Signal()

        def disconnect(slot, signal=signal):
            assert not layer.deleted, "accessing a cached pyqtBoundSignal of a deleted layer can segfault"
            signal.slots.remove(slot)
        signal.disconnect = disconnect
        setattr(layer, name, signal)
        signals.append(signal)
    env.project.layers["L"] = layer
    env.driver.add_host(Host("module", [env.row]))
    assert all(len(signal.slots) == 1 for signal in signals)
    layer.deleted = True
    del env.project.layers["L"]
    env.project.layersRemoved.emit(["L"])
    assert not env.driver._layers
    assert not env.driver._layer_slots


def test_removed_host_signals_and_project_teardown_are_disconnected(env):
    host = Host("module", [env.row])
    host.picks_changed = Signal()
    env.driver.add_host(host)
    env.driver.remove_host("module")
    assert not env.layer.subsetStringChanged.slots and not host.picks_changed.slots
    env.driver.add_host(host)
    env.driver.teardown()
    env.driver.teardown()
    assert not env.layer.subsetStringChanged.slots
    assert not env.project.cleared.slots
    assert not host.picks_changed.slots


def test_project_reset_drops_even_readings_of_matching_layer_ids(env):
    env.driver.add_host(Host("module", [env.row]))
    env.driver.refresh_stats()
    env.project.cleared.emit()
    env.driver.refresh_stats()
    assert env.adapter.range_reading.call_count == 2


def summary_rows(env):
    stat = env.model.make([], "stat", "L", "layer", field="n", aggregate="sum")
    chart = env.model.make([stat], "chart", "L", "layer", field="n", numeric=True)
    return [stat, chart]


def test_summaries_are_shared_between_hosts_and_not_reread_for_pending_controls(env):
    rows = summary_rows(env)
    first, second = Host("first", rows), Host("second", rows)
    env.adapter.chart_bars.return_value = [{"low": 0, "high": 10, "count": 2}]
    env.driver.add_host(first)
    env.driver.add_host(second)
    env.driver.refresh_stats()
    first.rows = rows + [dict(env.row, id="pending", low=5)]  # prepared, but no Filter: the layer has not changed
    env.driver.refresh("first")
    env.driver.refresh_stats()
    env.adapter.stat_value.assert_called_once()
    env.adapter.chart_bars.assert_called_once()
    assert first.set_value.call_count == second.set_value.call_count == 2


@pytest.mark.parametrize("signal", [
    "subsetStringChanged", "featureAdded", "featuresDeleted", "attributeValueChanged", "afterRollBack",
    "afterCommitChanges", "dataSourceChanged", "dataChanged", "updatedFields", "geometryChanged",
])
def test_summaries_are_reread_after_filter_data_or_schema_changes(env, signal):
    env.driver.add_host(Host("module", summary_rows(env)))
    env.adapter.chart_bars.return_value = []
    env.driver.refresh_stats()
    env.adapter.stat_value.return_value = 7
    getattr(env.layer, signal).emit()
    env.driver.refresh_stats()
    assert env.adapter.stat_value.call_count == env.adapter.chart_bars.call_count == 2


def test_data_changed_invalidates_summaries_without_losing_wide_open_range_readings(env):
    env.driver.add_host(Host("module", summary_rows(env) + [env.row]))
    env.driver.refresh_stats()
    env.layer.dataChanged.emit()
    env.driver.refresh_stats()
    assert env.adapter.stat_value.call_count == 2
    env.adapter.range_reading.assert_called_once()


def test_summary_cache_separates_fields_aggregates_modes_and_subsets(env):
    stat, chart = summary_rows(env)
    host = Host("module", [stat, dict(stat, id="sum-other", field="other"),
                           dict(stat, id="mean", aggregate="mean"), chart,
                           dict(chart, id="categories", mode="categories")])
    env.driver.add_host(host)
    env.driver.refresh_stats()
    env.driver.refresh_stats()
    assert env.adapter.stat_value.call_count == 3 and env.adapter.chart_bars.call_count == 2
    # Even a subset changed without a signal cannot reuse the previous layer view.
    env.layer.subsetString = lambda: '"n" > 5'
    env.driver.refresh_stats()
    assert env.adapter.stat_value.call_count == 6 and env.adapter.chart_bars.call_count == 4


def test_a_figure_kept_between_two_looks_is_still_said_an_estimate(env, monkeypatch):
    """The count kept until the layer changes is the one that was read, its mark included."""
    path = importlib.util.spec_from_file_location("fm_counts_of_driver", ROOT / "adapters/qgis/feature_count.py")
    counts = importlib.util.module_from_spec(path)
    path.loader.exec_module(counts)
    monkeypatch.setattr(env.module, "number_text", lambda value: f"{'≈ ' if hasattr(value, 'estimated') else ''}{value}")
    row = env.model.make([], "stat", "L", "layer", aggregate="count")
    host = Host("module", [row])
    env.driver.add_host(host)
    env.adapter.stat_value.return_value = counts.Estimate(300_000)
    for _look in range(2):
        env.driver.refresh_stats()
        assert host.set_value.call_args.args == (row["id"], "≈ 300000")
    assert env.adapter.stat_value.call_count == 1


def test_missing_summaries_are_retried_and_empty_charts_are_cached(env):
    env.driver.add_host(Host("module", summary_rows(env)))
    env.adapter.stat_value.return_value = env.adapter.chart_bars.return_value = None
    env.driver.refresh_stats()
    env.driver.refresh_stats()
    assert env.adapter.stat_value.call_count == env.adapter.chart_bars.call_count == 2
    env.adapter.stat_value.return_value, env.adapter.chart_bars.return_value = 0, []
    env.driver.refresh_stats()
    env.driver.refresh_stats()
    assert env.adapter.stat_value.call_count == env.adapter.chart_bars.call_count == 3


def test_hosts_cannot_modify_each_others_cached_chart_bars(env):
    _stat, chart = summary_rows(env)
    first, second = Host("first", [chart]), Host("second", [chart])
    env.adapter.chart_bars.return_value = [{"low": 0, "high": 10, "count": 2}]
    first.set_bars.side_effect = lambda _id, bars: bars[0].update(count=99)
    env.driver.add_host(first)
    env.driver.add_host(second)
    env.driver.refresh_stats()
    assert second.set_bars.call_args.args[1][0]["count"] == 2


def test_summary_cache_is_dropped_on_project_reset_layer_replacement_and_last_host_removal(env):
    host = Host("module", summary_rows(env))
    env.driver.add_host(host)
    env.driver.refresh_stats()
    env.project.cleared.emit()
    env.driver.refresh_stats()
    assert env.adapter.stat_value.call_count == 2
    replacement = types.SimpleNamespace(id=lambda: "L", subsetString=lambda: "", **{
        name: Signal() for name in ("subsetStringChanged",) + env.driver.CHANGES})
    env.project.layers["L"] = replacement
    env.project.layersAdded.emit([replacement])
    env.driver.refresh_stats()
    assert env.adapter.stat_value.call_count == 3
    assert not env.layer.dataChanged.slots
    env.driver.remove_host("module")
    env.driver.add_host(host)
    env.driver.refresh_stats()
    assert env.adapter.stat_value.call_count == 4


def test_hidden_widgets_hold_no_old_summary_reads(env):
    host = Host("module", summary_rows(env))
    env.driver.add_host(host)
    env.driver.refresh_stats()
    host.visible = False
    env.driver.refresh_stats()
    host.visible = True
    env.driver.refresh_stats()
    assert env.adapter.stat_value.call_count == 2


def test_a_notification_during_a_summary_read_forces_a_new_read(env):
    stat, _chart = summary_rows(env)
    env.driver.add_host(Host("module", [stat]))

    def read(_row):
        env.layer.dataChanged.emit()
        return 4

    env.adapter.stat_value.side_effect = read
    env.driver.refresh_stats()
    env.driver.refresh_stats()
    assert env.adapter.stat_value.call_count == 2


@pytest.mark.parametrize("origin, reads", [(1, 1), (3, 1), (2, 2), (4, 2), (0, 2)])
def test_virtual_and_joined_fields_are_not_cached_as_local_data(env, origin, reads):
    env.layer.fields = lambda: types.SimpleNamespace(lookupField=lambda name: 0,
                                                   fieldOrigin=lambda index: types.SimpleNamespace(value=origin))
    env.driver.add_host(Host("module", summary_rows(env)))
    env.driver.refresh_stats()
    env.driver.refresh_stats()
    assert env.adapter.stat_value.call_count == env.adapter.chart_bars.call_count == reads


def test_a_deleted_layer_during_summary_refresh_does_not_read_its_data(env):
    env.driver.add_host(Host("module", summary_rows(env)))

    def deleted():
        raise RuntimeError("wrapped C/C++ object has been deleted")

    env.layer.subsetString = deleted
    env.driver.refresh_stats()
    env.adapter.stat_value.assert_not_called()
    env.adapter.chart_bars.assert_not_called()


def test_an_old_hosts_destruction_cannot_unregister_its_replacement(env):
    old, new = Host("module_m1", [env.row]), Host("module_m1", [env.row])
    old.destroyed, new.destroyed = Signal(), Signal()
    env.driver.add_host(old)
    env.driver.add_host(new)
    env.driver.remove_host("module_m1", old)
    old.destroyed.emit()
    assert env.driver._hosts["module_m1"] is new
    assert len(env.layer.subsetStringChanged.slots) == 1
    new.destroyed.emit()
    assert not env.driver._hosts
    assert not env.layer.subsetStringChanged.slots


def test_driver_installation_is_independent_of_the_agent_and_installed_once(env):
    dock = Object()
    driver = env.module.install_widgets_driver(dock)
    assert driver is dock._fm_widgets_driver and not driver._hosts
    assert env.module.install_widgets_driver(dock) is driver
    host = Host("module_m1", [env.row])
    driver.add_host(host)
    driver.refresh_stats()
    host.set_bars.assert_called_once()
    driver.teardown()


def test_the_dock_installs_the_driver_at_setup_and_the_agent_option_leaves_it(env, monkeypatch):
    chat = types.ModuleType(PKG + ".ui.controllers.agent_chat_controller")
    chat.AgentChatController, chat.agent_enabled = Mock(), lambda config: False
    monkeypatch.setitem(sys.modules, chat.__name__, chat)
    layout = types.ModuleType(PKG + ".ui.layout")
    layout.__path__ = []
    mockup = types.ModuleType(PKG + ".ui.layout.mockup_layout")
    mockup.add_agent_section = Mock()
    monkeypatch.setitem(sys.modules, layout.__name__, layout)
    monkeypatch.setitem(sys.modules, mockup.__name__, mockup)
    tree = ast.parse((ROOT / "filter_mate_dockwidget.py").read_text())
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "FilterMateDockWidget")
    method = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "install_agent_panel")
    installs = [node.name for node in cls.body if isinstance(node, ast.FunctionDef) and any(
        isinstance(call, ast.Call) and getattr(call.func, "id", "") == "install_widgets_driver"
        for call in ast.walk(node))]
    assert installs and "install_agent_panel" not in installs  # the custom panels have it with AGENT turned off
    namespace = {"__package__": PKG, "logger": logging.getLogger("test")}
    exec(compile(ast.Module(body=[method], type_ignores=[]), "filter_mate_dockwidget.py", "exec"), namespace)
    dock = Object()
    dock.CONFIG_DATA, dock.restore_section_panels = {}, Mock()
    namespace["install_agent_panel"](dock, types.SimpleNamespace(get_public_api=lambda: "plugin-api"))
    assert not hasattr(dock, "_fm_widgets_driver")
    chat.AgentChatController.assert_not_called()
    dock.restore_section_panels.assert_called_once()


def test_a_section_crosses_the_zones_the_panels_keep_for_its_cloud(env):
    driver, cloud = env.driver, types.SimpleNamespace(id=lambda: "C")
    wkt = "Polygon ((0 100, 100 100, 100 200, 0 200, 0 100))"
    zone = dict(id="m1.w9", kind="map_zone", layer_id="C", layer_name="LiDAR", field="XY", title="Zone", wkt=wkt,
                area=10000.0, on=True)
    hosts = [Host("module_m1", []), Host("module_m2", []), Host("module_m3", [])]
    hosts[0].choices = lambda: [zone, dict(zone, id="m1.w8", layer_id="R", field="@", wkt="Polygon ((0 0, 1 0, 1 1, 0 0))")]
    hosts[1].choices = lambda: [dict(zone, id="m2.w9", wkt="", area=None)]  # cleared
    hosts[2].choices = lambda: [dict(zone, id="m3.w9", wkt="Polygon ((5 5, 6 5, 6 6, 5 5))", on=False)]
    for host in hosts:
        driver.add_host(host)
    driver.shares = lambda host_id: True  # one choice for all the panels
    assert driver.boxes("module_m2", cloud) == [wkt]
    driver.shares = lambda host_id: False
    assert driver.boxes("module_m2", cloud) == [] and driver.boxes("module_m1", cloud) == [wkt]
    driver.teardown()


def test_the_choice_of_a_raster_is_the_one_of_the_panels_of_its_duo(env):
    driver, raster = env.driver, types.SimpleNamespace(id=lambda: "R")
    wkt = "Polygon ((0 0, 10 0, 10 10, 0 10, 0 0))"
    zone = dict(id="m1.w9", kind="map_zone", layer_id="R", layer_name="Height", field="@", title="Zone", wkt=wkt,
                area=100.0, on=True)
    hosts = [Host("module_m1", []), Host("module_m2", [])]
    hosts[0].choices = lambda: [zone, dict(zone, id="m1.w8", layer_id="C", field="XY")]  # a zone of a cloud: not its
    hosts[1].choices = lambda: []
    for host in hosts:
        driver.add_host(host)
    driver.shares = lambda host_id: False
    chosen = driver.raster_choice("module_m1", raster)
    assert chosen is not None and not chosen.is_empty and len(chosen.zones) == 1
    assert driver.raster_choice("module_m2", raster) is None
    driver.teardown()


def test_the_picture_of_a_clicked_object_is_drawn_once_in_the_background(env, monkeypatch):
    package = types.ModuleType(PKG + ".adapters.modules")
    package.__path__ = [str(ROOT / "adapters" / "modules")]
    drawing = types.ModuleType(PKG + ".adapters.modules.raster_object")
    asked, ready, jobs = [], [], []
    drawing.ready = lambda: ready.append(1) or False
    drawing.picture_key = lambda layer, wkt, side: (layer.id(), wkt, side)
    drawing.draw_picture = lambda layer, wkt, side, done: asked.append((wkt, side, done)) or jobs.append(Mock()) or jobs[-1]
    package.raster_object = drawing
    monkeypatch.setitem(sys.modules, package.__name__, package)
    monkeypatch.setitem(sys.modules, drawing.__name__, drawing)
    driver, shown = env.driver, []
    from core.modules import kinds
    row = kinds.get("clicked_object").make(dict(id="m1.w1", kind="clicked_object", layer_id="L",
                                                layer_name="Photo", title="", field=""))
    host = Host("module", [dict(row, object_wkt="Polygon ((0 0, 1 0, 1 1, 0 0))"), dict(row, id="w2")])
    host.show_read = lambda row_id, method, value: shown.append((row_id, method, value))
    driver.add_host(host)
    driver.refresh_stats()
    assert ready == [1]  # once a turn, for all the cards
    assert [(wkt, side) for wkt, side, _done in asked] == [("Polygon ((0 0, 1 0, 1 1, 0 0))", driver.PICTURE)]
    assert (row["id"], "set_picture", None) in shown and ("w2", "set_picture", None) in shown
    driver.refresh_stats()
    assert len(asked) == 1  # being drawn: not asked again
    image = object()
    asked[0][2](image)
    shown.clear()
    driver.refresh_stats()
    assert (row["id"], "set_picture", image) in shown and len(asked) == 1
    host.rows[0]["object_wkt"] = "Polygon ((5 5, 6 5, 6 6, 5 5))"
    driver.refresh_stats()
    asked[1][2](None)  # it cannot be drawn: kept so, not asked at each turn
    shown.clear()
    driver.refresh_stats()
    assert len(asked) == 2 and (row["id"], "set_picture", None) in shown
    assert (row["id"], "set_picture", image) not in shown
    late = asked[1][2]
    driver._forget_pictures()  # another project
    late(image)
    assert driver._pictures == {} and all(job.cancelWithoutBlocking.called for job in jobs)
    driver.refresh_stats()  # the same project read again: its picture is asked again at once
    assert len(asked) == 3 and asked[2][0] == "Polygon ((5 5, 6 5, 6 6, 5 5))"


def picture_env(env, monkeypatch, cards):
    """The driver with ``cards`` clicked objects in view; the fake drawing; a style that can change."""
    package = types.ModuleType(PKG + ".adapters.modules")
    package.__path__ = [str(ROOT / "adapters" / "modules")]
    drawing = types.ModuleType(PKG + ".adapters.modules.raster_object")
    asked, style = [], [1]
    drawing.ready = lambda: False
    drawing.picture_key = lambda layer, wkt, side: (layer.id(), wkt, style[0])
    drawing.draw_picture = lambda layer, wkt, side, done: asked.append((wkt, done)) or Mock()
    package.raster_object = drawing
    monkeypatch.setitem(sys.modules, package.__name__, package)
    monkeypatch.setitem(sys.modules, drawing.__name__, drawing)
    from core.modules import kinds
    rows = [kinds.get("clicked_object").make(dict(id=f"m1.w{index}", kind="clicked_object", layer_id="L",
                                                  layer_name="Photo", title="", field=""))
            for index in range(cards)]
    host, shown = Host("module", [dict(row, object_wkt=f"Point ({index} 0)") for index, row in enumerate(rows)]), []
    host.show_read = lambda row_id, method, value: shown.append((row_id, method, value))
    env.driver.add_host(host)
    return asked, style, shown


def test_a_picture_drawn_again_for_another_style_keeps_the_one_before_until_then(env, monkeypatch):
    asked, style, shown = picture_env(env, monkeypatch, 1)
    env.driver.refresh_stats()
    image = object()
    asked[0][1](image)
    style[0] = 2  # the stretch of the photo, written again by the map
    shown.clear()
    env.driver.refresh_stats()
    assert len(asked) == 2 and ("m1.w0", "set_picture", image) in shown  # no blank while it is drawn


def test_the_pictures_in_view_all_stay_beyond_those_kept(env, monkeypatch):
    env.driver.PICTURES = 2
    asked, _style, _shown = picture_env(env, monkeypatch, 3)
    env.driver.refresh_stats()
    for _wkt, done in list(asked):
        done(object())
    env.driver.refresh_stats()
    env.driver.refresh_stats()
    assert len(asked) == 3 and len(env.driver._pictures) == 3  # not drawn again and again


def test_the_pictures_of_the_objects_alike_are_asked_for_those_shown_only(env, monkeypatch):
    asked, _style, _shown = picture_env(env, monkeypatch, 0)
    from core.modules import kinds
    from core.modules.similar_objects import print_of, searched
    found = [dict(wkt=f"Point ({index} 1)", area=4.0, score=0.9 - index / 10) for index in range(4)]
    row = searched(kinds.get("objects_alike").make(dict(id="m1.w9", kind="objects_alike", layer_id="L",
                                                        layer_name="Photo", title="", field="")), "Point (0 0)", found)
    host, shown = Host("alike", [row]), []
    host.show_read = lambda row_id, method, value: shown.append((row_id, method, value))
    env.driver.add_host(host)
    env.driver.refresh_stats()
    assert [wkt for wkt, _done in asked] == ["Point (0 1)", "Point (1 1)", "Point (2 1)"]  # 60 % is less than 68 %
    image = object()
    asked[0][1](image)
    shown.clear()
    env.driver.refresh_stats()
    assert shown == [("m1.w9", "set_pictures", {print_of("Point (0 1)"): image, print_of("Point (1 1)"): None,
                                                print_of("Point (2 1)"): None})]


# --- a list of one on a layer too large to read (lot 4 of the audit, PR 0) ----------------------------------------

def _pick_host(env, **args):
    choosers = importlib.import_module(PKG + ".core.modules.choosers")
    row = choosers.make_pick(dict(id="m1.w1", kind="pick", layer_id="L", layer_name="Places", title="", field="name"),
                             key="id", **args)
    host, shown = Host("module", [row]), []
    host.module_id = lambda: "m1"
    host.show_read = lambda row_id, method, *values: shown.append((row_id, method, *values)[:2 + (method == "set_searched")])
    env.driver.add_host(host)
    env.driver.refresh_stats()
    return shown


def test_a_list_of_one_on_a_layer_not_read_searches_it(env):
    assert ("m1.w1", "set_searched", None) in _pick_host(env)


def test_the_search_reads_the_layer_without_what_its_panel_wrote_on_it(env):
    import types as _types
    env.driver.facets = _types.SimpleNamespace(alone=lambda row: None, of=lambda host_id: None, turn=lambda: None,
                                               unwritten=lambda module_id, layer, row: f"base of {module_id} for {row['id']}")
    assert ("m1.w1", "set_searched", "base of m1 for m1.w1") in _pick_host(env)


def test_a_list_of_several_or_a_web_service_is_still_not_read(env, monkeypatch):
    assert ("m1.w1", "set_unread") in _pick_host(env, mode="multiple_selection")
    monkeypatch.setattr(env.module, "is_web_service", lambda layer: True)
    assert ("m1.w1", "set_unread") in _pick_host(env)


def test_a_list_of_one_read_with_more_options_than_it_holds_searches_its_layer(env):
    import types as _types
    reading = _types.SimpleNamespace(counts=lambda row: True,
                                     options=lambda panel, row: [(key, str(key)) for key in range(20_001)])
    env.driver.facets = _types.SimpleNamespace(alone=lambda row: None, of=lambda host_id: reading, turn=lambda: None,
                                               unwritten=lambda module_id, layer, row: "")
    assert ("m1.w1", "set_searched", "") in _pick_host(env)
    reading.options = lambda panel, row: [(key, str(key)) for key in range(20_000)]
    assert ("m1.w1", "set_options") in _pick_host(env)


def test_several_of_more_options_than_a_list_holds_says_the_layer_is_too_large(env):
    import types as _types
    reading = _types.SimpleNamespace(counts=lambda row: True,
                                     options=lambda panel, row: [(key, str(key)) for key in range(20_001)])
    env.driver.facets = _types.SimpleNamespace(alone=lambda row: None, of=lambda host_id: reading, turn=lambda: None)
    assert ("m1.w1", "set_unread") in _pick_host(env, mode="multiple_selection")
