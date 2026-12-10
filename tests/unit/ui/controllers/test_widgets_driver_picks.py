"""Every host composes only its currently built chart choices, independently of filter writes."""
import importlib
import types

import pytest

from . import test_widgets_driver as support

env = support.env
pytestmark = pytest.mark.unit


def picked(value):
    return dict(values=[value], others=False, named=[value])


class Host(support.Host):
    def __init__(self, name, rows, choices=None, immediate=False):
        super().__init__(name, rows, immediate)
        self.choices = choices or {}
        self.picks_changed = support.Signal()

    def picks(self):
        return self.choices


@pytest.fixture
def selection(env, monkeypatch):
    module = importlib.import_module(support.PKG + ".adapters.modules.chart_selection")
    module.quote_field = lambda value: '"' + value + '"'
    module.quote_value = lambda value: "'" + str(value).replace("'", "''") + "'"
    calls = []

    def select(layer, expression):
        calls.append((layer, expression))
        if layer is not None:
            layer.selected_expression = expression
        return layer is not None

    monkeypatch.setattr(module, "select", select)
    rows = [dict(id="c1", kind="chart", layer_id="L", field="type"),
            dict(id="c2", kind="chart", layer_id="L", field="commune"),
            dict(id="c3", kind="chart", layer_id="M", field="other")]
    host = Host("module", rows)
    env.driver.add_host(host)
    return types.SimpleNamespace(module=module, calls=calls, host=host)


def test_two_charts_of_a_layer_cross(env, selection):
    selection.host.choices = {"c1": picked("école"), "c2": picked("Lyon")}
    selection.host.picks_changed.emit("c2")
    assert env.layer.selected_expression == '("type" IN (\'école\')) AND ("commune" IN (\'Lyon\'))'
    assert len(selection.calls) == 1
    env.adapter.apply_layer.assert_not_called()
    selection.host.save_widgets.assert_not_called()


def test_another_layer_is_left_alone(env, selection):
    selection.host.choices = {"c1": picked("école"), "c3": picked("elsewhere")}
    selection.host.picks_changed.emit("c1")
    assert env.layer.selected_expression == '("type" IN (\'école\'))'


def test_a_rebuilt_control_has_no_choice(env, selection):
    selection.host.choices = {"c1": picked("école"), "c2": picked("Lyon")}
    selection.host.picks_changed.emit("c2")
    selection.host.choices.pop("c1")
    selection.host.picks_changed.emit("c2")
    assert env.layer.selected_expression == '("commune" IN (\'Lyon\'))'


def test_last_choice_cleared_clears_the_selection(env, selection):
    selection.host.choices = {"c1": picked("école")}
    selection.host.picks_changed.emit("c1")
    selection.host.choices.clear()
    selection.host.picks_changed.emit("c1")
    assert env.layer.selected_expression == ""


def test_layer_gone_is_safe(env, selection):
    env.adapter.widget_layer = lambda row: None
    selection.host.choices = {"c1": picked("école")}
    selection.host.picks_changed.emit("c1")
    assert selection.calls == [(None, '("type" IN (\'école\'))')]


def test_removed_host_disconnects_its_pick_signal(env, selection):
    env.driver.remove_host("module")
    selection.host.picks_changed.emit("c1")
    assert selection.calls == [] and selection.host.picks_changed.slots == []


def test_unknown_row_is_ignored(env, selection):
    selection.host.picks_changed.emit("gone")
    assert selection.calls == []


def test_another_host_does_not_constrain_the_clicked_host(env, selection):
    other = Host("another", selection.host.rows, {"c2": picked("Paris")})
    env.driver.add_host(other)
    selection.host.choices = {"c1": picked("école")}
    selection.host.picks_changed.emit("c1")
    assert env.layer.selected_expression == '("type" IN (\'école\'))'


def test_immediate_dashboard_hosts_also_select_without_filtering(env, selection):
    host = Host("agent", selection.host.rows, {"c1": picked("école")}, immediate=True)
    env.driver.add_host(host)
    host.picks_changed.emit("c1")
    assert env.layer.selected_expression == '("type" IN (\'école\'))'
    env.adapter.apply_layer.assert_not_called()
    host.save_widgets.assert_not_called()
