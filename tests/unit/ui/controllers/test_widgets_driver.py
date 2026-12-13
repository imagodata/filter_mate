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
            slot(*args)


class Object:
    def __init__(self, parent=None):
        pass


class Host:
    def __init__(self, name, rows, immediate=True):
        self.name, self.rows, self.live = name, rows, immediate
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

    def immediate(self):
        return self.live


@pytest.fixture
def env(monkeypatch):
    for suffix in ("", ".ui", ".ui.controllers", ".ui.widgets", ".core", ".adapters", ".adapters.agent"):
        package = types.ModuleType(PKG + suffix)
        package.__path__ = [str(ROOT.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(ROOT)]
        monkeypatch.setitem(sys.modules, package.__name__, package)
    qt = types.ModuleType("qgis.PyQt.QtCore")
    qt.QObject, qt.pyqtSignal, qt.QTimer = Object, Signal, Mock(side_effect=lambda *_args: Mock())
    qt.QCoreApplication = types.SimpleNamespace(translate=lambda context, text: text)
    monkeypatch.setitem(sys.modules, qt.__name__, qt)
    project = types.SimpleNamespace(layers={}, **{name: Signal() for name in (
        "cleared", "readProject", "layersAdded", "layersRemoved")})
    project.mapLayer = project.layers.get
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsProject", types.SimpleNamespace(instance=lambda: project))
    adapter = types.ModuleType(PKG + ".adapters.agent.agent_widgets")
    adapter.widget_layer = lambda row: project.layers.get(row.get("layer_id"))
    adapter.apply_layer, adapter.stat_value, adapter.chart_bars = Mock(return_value=""), Mock(return_value=4), Mock()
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
    driver = module.WidgetsDriver(Object(), lambda: "api")
    layer = types.SimpleNamespace(id=lambda: "L", subsetString=lambda: "", **{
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
    driver.add_host(Host("agent", [env.row]))
    driver.add_host(Host("module", [env.row], immediate=False))
    assert len(signal.slots) == 1
    driver.remove_host("agent")
    assert len(signal.slots) == 1
    driver.remove_host("module")
    assert signal.slots == []


def test_a_host_that_is_not_immediate_filters_and_saves_nothing(env):
    host = Host("module", [env.row], immediate=False)
    env.driver.add_host(host)
    host.changed.emit(dict(env.row, low=5))
    host.remove_requested.emit(env.row["id"])
    host.save_widgets.assert_not_called()
    env.adapter.apply_layer.assert_not_called()


def test_immediate_changes_save_apply_and_ignore_their_own_subset_signal(env):
    host = Host("agent", [env.row])
    env.driver.add_host(host)
    env.adapter.apply_layer.side_effect = lambda *args: env.layer.subsetStringChanged.emit() or ""
    host.changed.emit(dict(env.row, low=5))
    assert host.rows[0]["low"] == 5
    assert host.save_widgets.call_count == 1
    assert env.adapter.apply_layer.call_args.args[-1] == "api"
    host.set_error.assert_called_with(env.row["id"], "")


def test_refused_dashboard_change_keeps_the_criterion_that_the_layer_holds(env):
    row = dict(env.row, low=2)
    host = Host("agent", [row])
    env.driver.add_host(host)
    env.adapter.apply_layer.return_value = "refused"
    host.changed.emit(dict(row, low=3))
    assert host.rows == [row]
    host.save_widgets.assert_not_called()
    host.set_widgets.assert_called_with([row])
    host.set_error.assert_called_once_with(row["id"], "refused")


def test_dashboard_chart_choice_filters_only_when_explicitly_applied_and_can_be_undone(env):
    row = env.model.make([], "chart", "L", "layer", field="n")
    pick = dict(values=[4, None], named=[2, 4], others=False)
    host = Host("agent", [row])
    host.picks = lambda: {row["id"]: pick}
    host.clear_picks = Mock()
    env.driver.add_host(host)
    env.adapter.apply_layer.assert_not_called()

    env.driver._dashboard_action("agent", "filter", row["id"])
    assert host.rows == [dict(row, applied_pick=pick)]
    assert env.model.widget_conditions(host.rows[0], env.adapter.quote_field, repr) == ['"n" IN (4) OR "n" IS NULL']
    assert env.model.parse(env.model.dumps(host.rows)) == host.rows
    env.driver.undo_dashboard("agent")
    assert host.rows == [row]
    assert env.adapter.apply_layer.call_count == 2


def test_dashboard_crosses_chart_choices_and_resets_only_the_requested_chart(env):
    bars = env.model.make([], "chart", "L", "layer", field="group")
    hist = env.model.make([bars], "chart", "L", "layer", field="n", numeric=True)
    host = Host("agent", [bars, hist])
    host.picks = lambda: {
        bars["id"]: dict(values=[], named=["a", None], others=True),
        hist["id"]: dict(low=1.0, high=2.0, last=False),
    }
    host.clear_picks = Mock()
    env.driver.add_host(host)
    env.driver._dashboard_action("agent", "filter", bars["id"])
    conditions = env.model.layer_conditions(host.rows, "L", env.adapter.quote_field, repr)
    escaped = repr("a")
    assert conditions == [f'NOT ("group" IN ({escaped}))', '"group" IS NOT NULL', '"n" >= 1.0', '"n" < 2.0']
    env.driver._dashboard_action("agent", "reset", bars["id"])
    assert env.model.layer_conditions(host.rows, "L", env.adapter.quote_field, repr) == ['"n" >= 1.0', '"n" < 2.0']
    env.driver.undo_dashboard("agent")
    assert env.model.layer_conditions(host.rows, "L", env.adapter.quote_field, repr) == conditions


def test_external_filter_changes_reflect_only_immediate_hosts_and_emit_layer_id(env):
    row = dict(env.row, low=5)
    agent, module = Host("agent", [row]), Host("module", [row], immediate=False)
    env.driver.add_host(agent)
    env.driver.add_host(module)
    changed = Mock()
    env.driver.layer_changed.connect(changed)
    env.layer.subsetStringChanged.emit()
    assert agent.rows[0] == env.row
    module.save_widgets.assert_not_called()
    env.adapter.apply_layer.assert_not_called()
    changed.assert_called_once_with("L")


def test_reflection_keeps_a_sql_widgets_choice_when_its_provider_filter_still_holds_it(env):
    from filtermate_core.filter.pk_formatter import qgis_string_literal, sql_string_literal
    row = env.model.make([], "values", "L", "layer", field="n", values=[r"a\b", "other"])
    row["chosen"] = [r"a\b"]
    host = Host("agent", [row])
    env.adapter.quote_value = qgis_string_literal
    env.adapter.value_quoter = Mock(return_value=sql_string_literal)
    env.layer.subsetString = lambda: '"n" IN (' + sql_string_literal(r"a\b") + ')'
    env.driver.add_host(host)
    env.layer.subsetStringChanged.emit()
    assert host.rows[0]["chosen"] == [r"a\b"]
    host.save_widgets.assert_not_called()
    env.adapter.value_quoter.assert_called_once_with(env.layer)


def test_hidden_host_is_not_read_and_resumes_when_shown(env):
    host = Host("module", [env.row], immediate=False)
    host.visible = False
    env.driver.add_host(host)
    env.driver.refresh_stats()
    env.adapter.range_reading.assert_not_called()
    host.visible = True
    env.driver.host_shown("module")
    env.driver.refresh_stats()
    env.adapter.range_reading.assert_called_once()
    host.set_bars.assert_called_once()


def test_shared_readings_and_host_local_open_ranges(env):
    first, second = Host("first", [env.row]), Host("second", [env.row], immediate=False)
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


def test_replacing_a_layer_with_the_same_id_disconnects_and_discards_its_readings(env):
    env.driver.add_host(Host("agent", [env.row]))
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
    env.driver.add_host(Host("agent", [env.row]))
    assert all(len(signal.slots) == 1 for signal in signals)
    layer.deleted = True
    del env.project.layers["L"]
    env.project.layersRemoved.emit(["L"])
    assert not env.driver._layers
    assert not env.driver._layer_slots


def test_removed_host_signals_and_project_teardown_are_disconnected(env):
    host = Host("agent", [env.row])
    env.driver.add_host(host)
    env.driver.remove_host("agent")
    host.changed.emit(dict(env.row, low=5))
    env.adapter.apply_layer.assert_not_called()
    env.driver.add_host(host)
    env.driver.teardown()
    env.driver.teardown()
    assert not env.layer.subsetStringChanged.slots
    assert not env.project.cleared.slots
    assert not host.changed.slots


def test_project_reset_drops_even_readings_of_matching_layer_ids(env):
    env.driver.add_host(Host("agent", [env.row]))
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
    first, second = Host("first", rows, immediate=False), Host("second", rows, immediate=False)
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
    env.driver.add_host(Host("module", summary_rows(env), immediate=False))
    env.adapter.chart_bars.return_value = []
    env.driver.refresh_stats()
    env.adapter.stat_value.return_value = 7
    getattr(env.layer, signal).emit()
    env.driver.refresh_stats()
    assert env.adapter.stat_value.call_count == env.adapter.chart_bars.call_count == 2


def test_data_changed_invalidates_summaries_without_losing_wide_open_range_readings(env):
    env.driver.add_host(Host("module", summary_rows(env) + [env.row], immediate=False))
    env.driver.refresh_stats()
    env.layer.dataChanged.emit()
    env.driver.refresh_stats()
    assert env.adapter.stat_value.call_count == 2
    env.adapter.range_reading.assert_called_once()


def test_summary_cache_separates_fields_aggregates_modes_and_subsets(env):
    stat, chart = summary_rows(env)
    host = Host("module", [stat, dict(stat, id="sum-other", field="other"),
                           dict(stat, id="mean", aggregate="mean"), chart,
                           dict(chart, id="categories", mode="categories")], immediate=False)
    env.driver.add_host(host)
    env.driver.refresh_stats()
    env.driver.refresh_stats()
    assert env.adapter.stat_value.call_count == 3 and env.adapter.chart_bars.call_count == 2
    # Even a subset changed without a signal cannot reuse the previous layer view.
    env.layer.subsetString = lambda: '"n" > 5'
    env.driver.refresh_stats()
    assert env.adapter.stat_value.call_count == 6 and env.adapter.chart_bars.call_count == 4


def test_missing_summaries_are_retried_and_empty_charts_are_cached(env):
    env.driver.add_host(Host("module", summary_rows(env), immediate=False))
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
    first, second = Host("first", [chart]), Host("second", [chart], immediate=False)
    env.adapter.chart_bars.return_value = [{"low": 0, "high": 10, "count": 2}]
    first.set_bars.side_effect = lambda _id, bars: bars[0].update(count=99)
    env.driver.add_host(first)
    env.driver.add_host(second)
    env.driver.refresh_stats()
    assert second.set_bars.call_args.args[1][0]["count"] == 2


def test_summary_cache_is_dropped_on_project_reset_layer_replacement_and_last_host_removal(env):
    host = Host("module", summary_rows(env), immediate=False)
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
    host = Host("module", summary_rows(env), immediate=False)
    env.driver.add_host(host)
    env.driver.refresh_stats()
    host.visible = False
    env.driver.refresh_stats()
    host.visible = True
    env.driver.refresh_stats()
    assert env.adapter.stat_value.call_count == 2


def test_a_notification_during_a_summary_read_forces_a_new_read(env):
    stat, _chart = summary_rows(env)
    env.driver.add_host(Host("module", [stat], immediate=False))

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
    env.driver.add_host(Host("module", summary_rows(env), immediate=False))
    env.driver.refresh_stats()
    env.driver.refresh_stats()
    assert env.adapter.stat_value.call_count == env.adapter.chart_bars.call_count == reads


def test_a_deleted_layer_during_summary_refresh_does_not_read_its_data(env):
    env.driver.add_host(Host("module", summary_rows(env), immediate=False))

    def deleted():
        raise RuntimeError("wrapped C/C++ object has been deleted")

    env.layer.subsetString = deleted
    env.driver.refresh_stats()
    env.adapter.stat_value.assert_not_called()
    env.adapter.chart_bars.assert_not_called()


def test_refused_removal_leaves_the_card_available_to_release_its_conditions(env):
    host = Host("agent", [dict(env.row, low=5)])
    env.driver.add_host(host)
    before = host.rows
    env.adapter.apply_layer.return_value = "refused"
    host.remove_requested.emit("w1")
    assert host.rows == before
    host.save_widgets.assert_not_called()
    env.adapter.apply_layer.assert_called_once_with(before, [], "L", "api")
    host.report_error.assert_called_once_with("refused")
    assert env.layer.subsetStringChanged.slots

    env.adapter.apply_layer.return_value = ""
    host.remove_requested.emit("w1")
    assert host.rows == []
    assert not env.layer.subsetStringChanged.slots


def test_an_old_hosts_destruction_cannot_unregister_its_replacement(env):
    old, new = Host("agent", [env.row]), Host("agent", [env.row])
    old.destroyed, new.destroyed = Signal(), Signal()
    env.driver.add_host(old)
    env.driver.add_host(new)
    env.driver.remove_host("agent", old)
    old.destroyed.emit()
    assert env.driver._hosts["agent"] is new
    assert len(env.layer.subsetStringChanged.slots) == 1
    new.destroyed.emit()
    assert not env.driver._hosts
    assert not env.layer.subsetStringChanged.slots


def test_driver_installation_is_independent_of_the_agent_and_updates_its_api(env):
    dock = Object()
    driver = env.module.install_widgets_driver(dock)
    assert driver is dock._fm_widgets_driver and not driver._hosts
    assert env.module.install_widgets_driver(dock, lambda: "ready") is driver
    host = Host("module_m1", [env.row], immediate=False)
    driver.add_host(host)
    driver.refresh_stats()
    host.set_bars.assert_called_once()
    assert driver._public_api() == "ready"
    driver.teardown()


def test_dock_installs_the_driver_when_the_agent_option_is_off(env, monkeypatch):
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
    namespace = {"__package__": PKG, "logger": logging.getLogger("test")}
    exec(compile(ast.Module(body=[method], type_ignores=[]), "filter_mate_dockwidget.py", "exec"), namespace)
    dock = Object()
    dock.CONFIG_DATA, dock.restore_section_panels = {}, Mock()
    namespace["install_agent_panel"](dock, types.SimpleNamespace(get_public_api=lambda: "plugin-api"))
    assert dock._fm_widgets_driver._public_api() == "plugin-api"
    assert not dock._fm_widgets_driver._hosts
    chat.AgentChatController.assert_not_called()
    dock.restore_section_panels.assert_called_once()
    dock._fm_widgets_driver.teardown()
