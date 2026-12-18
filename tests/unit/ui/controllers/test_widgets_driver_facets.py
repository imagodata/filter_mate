"""The widgets of two panels counted together (WidgetsDriver.facets): what each shows, what the map selects."""
import types
from unittest.mock import Mock

import pytest

from core.modules.facet_rows import Figure

from . import test_widgets_driver as support

env = support.env
pytestmark = pytest.mark.unit


class Host(support.Host):
    def __init__(self, name, rows):
        super().__init__(name, rows)
        self.set_figure, self.set_counts, self.set_selection, self.set_colors = (Mock() for _ in range(4))
        self.picks_changed = support.Signal()

    def module_id(self):
        return self.name[len("module_"):]

    def picks(self):
        return {}


class Reading:
    """What the choices leave: the figures given, and the features to select by layer."""
    layers = ("L", "V")

    def __init__(self, chosen=None, counted=("range", "values", "stat", "chart")):
        self.selected, self.counted = chosen or {}, counted

    def counts(self, row):
        return row["kind"] in self.counted

    def covers(self, layer_id):
        return layer_id in self.layers

    def chosen(self, layer_id):
        return self.selected.get(layer_id)

    def figure(self, panel, row):
        return Figure(24.0, 36.0)

    def bars(self, panel, row):
        return [dict(value="Café", label="Café", count=20)]

    def numbers(self, panel, row):
        return dict(bars=[1, 2], low=0, high=10)

    def value_counts(self, panel, row, values):
        return [len(values), 0]


@pytest.fixture
def read_together(env, monkeypatch):
    """A panel with a widget of each kind, and what is read for it."""
    rows = [env.row, dict(id="v", kind="values", layer_id="L", layer_name="layer", field="t", values=["a", "b"],
                          chosen=[], title=""),
            dict(id="s", kind="stat", layer_id="L", layer_name="layer", aggregate="count", title=""),
            dict(id="c", kind="chart", layer_id="L", layer_name="layer", field="t", mode="categories", title="")]
    host = Host("module_m1", rows)
    facets = types.SimpleNamespace(reading=Reading(), turn=Mock(), forget=Mock())
    facets.of = lambda host_id: facets.reading
    driver = env.driver
    driver.facets = facets
    for name in ("_range_shown", "_bar_colors", "_range_colors"):
        monkeypatch.setattr(driver, name, lambda *args: args[-1] if len(args) > 1 else None)
    monkeypatch.setattr(driver, "_value_colors", lambda row, values: {"a": "#ff0000"})
    driver.add_host(host)
    for mock in (host.set_figure, host.set_counts, host.set_bars, host.set_value, env.adapter.stat_value,
                 env.adapter.chart_bars, env.adapter.range_reading):
        mock.reset_mock()
    return types.SimpleNamespace(host=host, facets=facets, driver=driver)


def test_each_widget_shows_what_the_other_choices_leave_without_reading_its_layer(env, read_together):
    read_together.driver.refresh_stats()
    host = read_together.host
    host.set_figure.assert_called_once_with("s", Figure(24.0, 36.0))
    host.set_counts.assert_called_once_with("v", [2, 0])
    assert [call.args[0] for call in host.set_bars.call_args_list] == [env.row["id"], "c"]
    assert ("v", ["#ff0000", None]) in [call.args for call in host.set_colors.call_args_list]
    for read in (env.adapter.stat_value, env.adapter.chart_bars, env.adapter.range_reading):
        read.assert_not_called()


def test_a_widget_that_is_not_counted_there_reads_its_layer(env, read_together):
    read_together.facets.reading = Reading(counted=("values",))
    read_together.driver.refresh_stats()
    read_together.host.set_figure.assert_not_called()
    env.adapter.stat_value.assert_called()


def test_the_choices_select_what_they_leave_in_every_layer(env, read_together, monkeypatch):
    import importlib
    chart_selection = importlib.import_module(support.PKG + ".adapters.modules.chart_selection")
    choices = importlib.import_module(support.PKG + ".adapters.modules.choice_selection")
    monkeypatch.setattr(choices, "too_many", lambda layer: layer.id() == "big")
    calls = []
    monkeypatch.setattr(chart_selection, "select_ids", lambda layer, _expression="", *, ids=(): calls.append(
        (layer.id(), sorted(ids))) or True)
    read_together.facets.reading = Reading(chosen={"L": frozenset((3, 1)), "V": frozenset((7,))})
    read_together.driver._layers["V"] = types.SimpleNamespace(
        id=lambda: "V", selectedFeatureIds=lambda: [], selectedFeatureCount=lambda: 0)
    env.layer.selectedFeatureIds = lambda: []
    read_together.driver._select_choices("module_m1", env.layer, "L")
    assert calls == [("L", [1, 3]), ("V", [7])]


def test_what_the_panels_still_wait_for_is_selected_again_for_none_of_them(env, read_together, monkeypatch):
    """After an operation, or a choice of a panel that filters by itself: a panel whose widgets read their layers by
    themselves is passed, the first one read says what a layer keeps, and no panel follows a choice nobody made."""
    import importlib
    chart_selection = importlib.import_module(support.PKG + ".adapters.modules.chart_selection")
    choices = importlib.import_module(support.PKG + ".adapters.modules.choice_selection")
    monkeypatch.setattr(choices, "too_many", lambda layer: False)
    driver, calls, selected, followed = read_together.driver, [], [], []

    def select_ids(layer, _expression="", *, ids=()):
        calls.append((layer.id(), sorted(ids)))
        selected[:] = sorted(ids)
        return True

    monkeypatch.setattr(chart_selection, "select_ids", select_ids)
    env.layer.selectedFeatureIds = lambda: list(selected)
    env.layer.selectedFeatureCount = lambda: len(selected)
    for name in ("module_m2", "module_m3"):
        driver.add_host(Host(name, []))
    driver.shares = lambda host_id: host_id.startswith("module_")
    kept, other = Reading(chosen={"L": frozenset((3, 1))}), Reading(chosen={"L": frozenset((9,))})
    kept.layers = other.layers = ("L",)
    readings = {"module_m1": None, "module_m2": kept, "module_m3": other}
    read_together.facets.of = lambda host_id: readings[host_id]
    driver.chosen.connect(lambda *args: followed.append(args))
    driver._others_timer.start.reset_mock()
    driver.reselect()
    driver._others_timer.start.assert_called_once_with()
    driver._select_others()
    assert calls == [("L", [1, 3])] and not followed and not driver._quiet
    # The same reading for two panels that work together: read once
    readings.update(module_m1=kept, module_m3=kept)
    selected.clear()
    driver._last_selected.clear()
    driver._select_others()
    assert calls == [("L", [1, 3])] * 2
    # A choice made in a panel is still followed
    selected.clear()
    driver._last_selected.clear()
    driver._select_choices("module_m2", env.layer, "L")
    assert followed == [("module_m2", "L")]


def test_a_layer_left_to_a_panel_that_is_not_counted_keeps_its_selection(env, read_together, monkeypatch):
    """A panel that filters by a place waits on L and selected there by itself. The reading of another panel does not
    count it (``Reading.apart``): it neither takes that selection back nor replaces it, and the reading that does
    count the panel still says what L keeps."""
    import importlib
    chart_selection = importlib.import_module(support.PKG + ".adapters.modules.chart_selection")
    choices = importlib.import_module(support.PKG + ".adapters.modules.choice_selection")
    monkeypatch.setattr(choices, "too_many", lambda layer: False)
    driver, calls, selected = read_together.driver, [], [5, 6]

    def select_ids(layer, _expression="", *, ids=()):
        calls.append((layer.id(), sorted(ids)))
        selected[:] = sorted(ids)
        return True

    monkeypatch.setattr(chart_selection, "select_ids", select_ids)
    env.layer.selectedFeatureIds = lambda: list(selected)
    env.layer.selectedFeatureCount = lambda: len(selected)
    driver.add_host(Host("module_m2", []))
    driver.shares = lambda host_id: host_id.startswith("module_")
    driver._last_selected["L"] = ("module_m2", frozenset((5, 6)))
    first = Reading(chosen={})
    first.layers, first.apart = ("L",), frozenset(("L",))
    readings = {"module_m1": first, "module_m2": None}
    read_together.facets.of = lambda host_id: readings[host_id]
    driver._select_others()
    assert calls == [] and selected == [5, 6]
    # Its own reading counts it: the first one does not speak for L, the second one does
    second = Reading(chosen={"L": frozenset((7,))})
    second.layers = ("L",)
    readings["module_m2"] = second
    driver._select_others()
    assert calls == [("L", [7])]
    # A choice made in the first panel on that layer is crossed with what the other one waits for, by their
    # expressions: the reading alone would select without the place
    expressions = []
    monkeypatch.setattr(chart_selection, "select", lambda layer, expression="", **_more: expressions.append(
        expression) or True)
    driver._hosts["module_m1"].waiting = lambda layer, pointed=False: [] if pointed else ['"t" = \'a\'']
    driver._hosts["module_m2"].waiting = lambda layer, pointed=False: [] if pointed else ['"zone" = 1']
    first.selected = {"L": frozenset((1,))}
    driver._select_choices("module_m1", env.layer, "L")
    assert expressions == ['("t" = \'a\') AND ("zone" = 1)'] and ("L", [1]) not in calls


def test_the_choices_that_wait_again_after_an_operation_move_no_map(env, read_together, monkeypatch):
    """Undo or Unfilter leave choices that wait again: selected, and no panel follows a choice nobody made."""
    import importlib
    chart_selection = importlib.import_module(support.PKG + ".adapters.modules.chart_selection")
    choices = importlib.import_module(support.PKG + ".adapters.modules.choice_selection")
    monkeypatch.setattr(choices, "too_many", lambda layer: False)
    driver, selected, followed = read_together.driver, [], []
    monkeypatch.setattr(chart_selection, "select_ids", lambda layer, _expression="", *, ids=(): selected.__setitem__(
        slice(None), sorted(ids)) or True)
    env.layer.selectedFeatureIds = lambda: list(selected)
    env.layer.selectedFeatureCount = lambda: len(selected)
    env.layer.id = lambda: "L"
    reading = Reading(chosen={"L": frozenset((2, 4))})
    reading.layers = ("L",)
    read_together.facets.reading = reading
    driver.chosen.connect(lambda *args: followed.append(args))
    driver.select_waiting("module_m1", env.layer, quiet=True)
    assert selected == [2, 4] and not followed and not driver._quiet
    selected.clear()
    driver._last_selected.clear()
    driver.select_waiting("module_m1", env.layer)
    assert followed == [("module_m1", "L")]


def test_nothing_is_selected_again_without_panels_that_share_their_choices(env, read_together):
    driver = read_together.driver
    driver._others_timer.start.reset_mock()
    driver.reselect()  # the only host is not a panel
    driver._others_timer.start.assert_not_called()
    driver.shares = lambda host_id: True
    driver.facets = None
    driver.reselect()
    driver._others_timer.start.assert_not_called()


def test_two_states_of_the_data_of_a_layer_are_told_apart(env, read_together):
    driver = read_together.driver
    first = driver.stamp("L")
    env.layer.subsetStringChanged.emit()
    assert driver.stamp("L") == first  # another filter, the same data
    env.layer.dataChanged.emit()
    assert driver.stamp("L") != first


def test_another_project_forgets_the_layers_read(env, read_together):
    read_together.driver._project_reset()
    read_together.facets.forget.assert_called()


def test_the_layer_a_widget_tells_the_linked_features_of_is_watched(env, read_together):
    """A card tells the visits of a place: a visit added changes what it says, as a place edited does. The layer a
    figure is counted by is watched as well."""
    driver, host = read_together.driver, read_together.host
    visits = types.SimpleNamespace(id=lambda: "V", subsetString=lambda: "", **{
        name: support.Signal() for name in driver.CHANGES + ("subsetStringChanged", "selectionChanged")})
    env.project.layers["V"] = visits
    host.rows.append(dict(id="k", kind="record", layer_id="L", layer_name="layer", field="t", key="id", fields=[],
                          title="", related=dict(layer_id="V", layer_name="visits", fields=[])))
    driver.refresh("module_m1")
    assert set(driver._layers) == {"L", "V"}
    before = driver.stamp("V")
    visits.featureAdded.emit(1)
    assert driver.stamp("V") != before
    host.rows[-1] = dict(id="p", kind="stat", layer_id="L", layer_name="layer", aggregate="per", title="",
                         per=dict(layer_id="V", layer_name="visits"))
    driver.refresh("module_m1")
    assert set(driver._layers) == {"L", "V"}
    host.rows.pop()
    driver.refresh("module_m1")
    assert set(driver._layers) == {"L"}
