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


# --- a long layer, read in a task (2026-12-27): what a panel shows meanwhile ----------------------------------------


@pytest.fixture
def read_in_tasks(env, read_together):
    """The panel of ``read_together``, and another one: ``waits`` names those whose layers a task still reads."""
    import contextlib
    import importlib
    long_reads = importlib.import_module(support.PKG + ".adapters.modules.long_reads")
    facets, driver = read_together.facets, read_together.driver
    state = types.SimpleNamespace(waits=set(), inside=False, at_once=[])

    @contextlib.contextmanager
    def in_tasks():
        state.inside = True
        yield
        state.inside = False

    def left_by(host_id):
        if not state.inside:
            state.at_once.append(host_id)  # read on the thread of the interface
        elif host_id in state.waits:
            state.inside = False
            raise long_reads.Waits
        return facets.reading

    facets.in_tasks, facets.of, facets.reads = in_tasks, left_by, Mock()
    other = Host("module_m2", [dict(env.row)])
    driver.add_host(other)
    return types.SimpleNamespace(driver=driver, host=read_together.host, other=other, reads=facets.reads, state=state,
                                 facets=facets, long_reads=long_reads)


def test_a_panel_whose_layers_a_task_reads_keeps_what_it_shows_and_the_others_answer(env, read_in_tasks):
    driver, host, other = read_in_tasks.driver, read_in_tasks.host, read_in_tasks.other
    read_in_tasks.state.waits.add("module_m1")
    driver.refresh_stats()
    for shown in (host.set_figure, host.set_counts, host.set_bars, host.set_value):
        shown.assert_not_called()
    for read in (env.adapter.stat_value, env.adapter.chart_bars, env.adapter.range_reading):
        read.assert_not_called()  # nor read one by one meanwhile
    other.set_bars.assert_called_once()
    assert driver.loads("module_m1") and not driver.loads("module_m2")
    # The task is over: the figures are read again soon, and go to the panel that waited for them
    read_in_tasks.state.waits.clear()
    driver._selection_timer.start.reset_mock()
    driver.read_over()
    driver._selection_timer.start.assert_called_once_with(0)
    driver.refresh_stats()
    host.set_figure.assert_called_once_with("s", Figure(24.0, 36.0))
    assert not driver.loads("module_m1") and read_in_tasks.state.at_once == []


@pytest.fixture
def selected(monkeypatch, read_in_tasks):
    """What the map was told to select: ``[(layer, its features)]``."""
    import importlib
    monkeypatch.setattr(importlib.import_module(support.PKG + ".adapters.modules.choice_selection"), "too_many",
                        lambda layer: False)
    calls = []
    monkeypatch.setattr(importlib.import_module(support.PKG + ".adapters.modules.chart_selection"), "select_ids",
                        lambda layer, _expression="", *, ids=(): calls.append((layer.id(), sorted(ids))) or True)
    return calls


def test_a_choice_made_while_its_layer_is_read_selects_once_it_is(env, read_in_tasks, selected):
    driver, facets = read_in_tasks.driver, read_in_tasks.facets
    env.layer.selectedFeatureIds, env.layer.selectedFeatureCount = lambda: [], lambda: 0
    worked = []
    driver.worked.connect(lambda *args: worked.append(args))
    read_in_tasks.state.waits.add("module_m1")
    driver._picks_changed("module_m1", "c")
    driver._picks_changed("module_m1", "c")  # another click before it is read: one selection is owed, not two
    driver.refresh_stats()
    assert selected == [] and worked == []
    facets.reading = Reading(chosen={"L": frozenset((3, 1))})
    read_in_tasks.state.waits.clear()
    driver.refresh_stats()
    assert selected == [("L", [1, 3])] and worked == [("module_m1", "L")]
    driver.refresh_stats()
    assert len(selected) == 1


def test_what_a_panel_closed_meanwhile_had_chosen_is_not_selected(env, read_in_tasks, selected):
    driver = read_in_tasks.driver
    read_in_tasks.state.waits.add("module_m1")
    driver._picks_changed("module_m1", "c")
    driver.remove_host("module_m1")
    read_in_tasks.state.waits.clear()
    read_in_tasks.facets.reading = Reading(chosen={"L": frozenset((3, 1))})
    driver.refresh_stats()
    assert selected == [] and not driver.loads("module_m1")


def test_the_reading_is_given_up_with_the_last_panel(read_in_tasks):
    driver, reads = read_in_tasks.driver, read_in_tasks.reads
    driver.refresh_stats()
    reads.settle.assert_called()  # what no panel in view asked for goes at the end of each refresh
    driver.remove_host("module_m1")
    reads.forget.assert_not_called()
    driver.remove_host("module_m2")
    reads.forget.assert_called_once_with()


@pytest.mark.parametrize("left, claimed", [({}, None), ({"L": frozenset((9,))}, "module_m1")])
def test_a_selection_made_by_hand_while_a_choice_waits_is_kept(env, read_in_tasks, selected, left, claimed):
    """2026-12-28: a bar clicked while its layer is read, then features picked on the map, which take the bar back: the
    reading over, the bar of before emptied the selection. ``claimed``: picked for the panel, which keeps its bar."""
    driver, facets = read_in_tasks.driver, read_in_tasks.facets
    hand = [1, 2, 3]
    env.layer.selectedFeatureIds, env.layer.selectedFeatureCount = lambda: list(hand), lambda: len(hand)
    worked = []
    driver.worked.connect(lambda *args: worked.append(args))
    driver.claims = lambda _layer_id: claimed
    read_in_tasks.state.waits.add("module_m1")
    driver._picks_changed("module_m1", "c")
    driver._on_selection_changed("L")
    facets.reading = Reading(chosen=left)
    read_in_tasks.state.waits.clear()
    driver.refresh_stats()
    assert selected == [] and worked == []


@pytest.mark.parametrize("taken_back", ["reset", "another panel"])
def test_a_choice_taken_back_while_it_waits_selects_nothing(env, read_in_tasks, selected, taken_back):
    driver, facets = read_in_tasks.driver, read_in_tasks.facets
    env.layer.selectedFeatureIds, env.layer.selectedFeatureCount = lambda: [], lambda: 0
    worked = []
    driver.worked.connect(lambda *args: worked.append(args))
    read_in_tasks.state.waits.add("module_m1")
    driver._picks_changed("module_m1", "c")
    if taken_back == "reset":
        driver.drop_selection("module_m1")
    else:  # what it selected took the bars of the others back
        driver._clear_picks("L", "module_m2")
    facets.reading = Reading(chosen={})
    read_in_tasks.state.waits.clear()
    driver.refresh_stats()
    assert selected == [] and worked == [], "nor does EXPLORING follow it"


def test_a_bar_clicked_twice_while_its_layer_is_read_leaves_the_selection_of_before(env, read_in_tasks, selected):
    """Picked on the map before the first click: nothing is chosen in the panel, which did not select them."""
    driver, facets = read_in_tasks.driver, read_in_tasks.facets
    env.layer.selectedFeatureIds, env.layer.selectedFeatureCount = lambda: [1, 2], lambda: 2
    read_in_tasks.state.waits.add("module_m1")
    driver._picks_changed("module_m1", "c")
    driver._picks_changed("module_m1", "c")
    facets.reading = Reading(chosen={})
    read_in_tasks.state.waits.clear()
    driver.refresh_stats()
    assert selected == [] and not driver._owed


def test_what_the_mate_of_a_panel_had_chosen_waits_on(read_in_tasks):
    driver = read_in_tasks.driver
    read_in_tasks.state.waits.add("module_m1")
    driver._picks_changed("module_m1", "c")
    driver._clear_picks("elsewhere", "module_m2")
    driver._clear_picks("L", scope="extent")  # the map moved: only the bars of a part of the map are taken back
    assert list(driver._owed) == [("module_m1", "L")]


def test_filter_reads_at_once_what_was_just_chosen(env, read_in_tasks, selected):
    """Filter started from the choice of before, as long as the layers were being read."""
    driver, state = read_in_tasks.driver, read_in_tasks.state
    env.layer.selectedFeatureIds, env.layer.selectedFeatureCount = lambda: [], lambda: 0
    driver.select_now()
    assert state.at_once == [], "nothing waits: nothing is read"
    state.waits.add("module_m1")
    driver._picks_changed("module_m1", "c")
    read_in_tasks.facets.reading = Reading(chosen={"L": frozenset((3, 1))})
    driver.select_now()
    assert selected == [("L", [1, 3])] and set(state.at_once) == {"module_m1"}
    state.waits.clear()
    driver.refresh_stats()
    assert len(selected) == 1


def test_a_choice_waits_for_the_layer_put_back_under_the_same_id(env, read_in_tasks, monkeypatch):
    """The one it was made on is gone: calling it raises."""
    import importlib
    driver, gone, asked = read_in_tasks.driver, [], []
    monkeypatch.setattr(importlib.import_module(support.PKG + ".adapters.modules.chart_selection"), "select",
                        lambda layer, expression: asked.append((layer.id(), expression)) or True)
    monkeypatch.setattr(importlib.import_module(support.PKG + ".adapters.modules.choice_selection"), "too_many",
                        lambda layer: layer.id() == "too many")

    def layer_id():
        if gone:
            raise RuntimeError("wrapped C/C++ object of type QgsVectorLayer has been deleted")
        return "L"
    old = types.SimpleNamespace(id=layer_id, type=lambda: 0)
    env.layer.selectedFeatureIds, env.layer.selectedFeatureCount = lambda: [], lambda: 0
    read_in_tasks.host.waiting = lambda layer, pointed=False: [] if pointed else [f"{layer.id()} > 3"]
    read_in_tasks.state.waits.add("module_m1")
    driver.select_waiting("module_m1", old)
    gone.append(True)
    read_in_tasks.facets.reading = None  # its widgets read the layer by themselves
    read_in_tasks.state.waits.clear()
    driver.refresh_stats()
    assert asked == [("L", "(L > 3)")]


# --- a widget that reads a long layer by itself -----------------------------------------------------------------------


class Task:
    """What ``submit_query`` makes, run when the test says so; ``features``: what its layer gives."""

    def __init__(self, compute, deliver, features):
        self.compute, self.deliver, self.given, self.error = compute, deliver, features, None
        self.over, self.cancelled, self.after = False, False, []

    def features(self, _request, _source=None):
        return iter(self.given)

    def isCanceled(self):  # noqa: N802 - QGIS name
        return self.cancelled

    def when_settled(self, callback):
        self.after.append(callback)

    def cancel(self):
        self.cancelled = True
        self.finish()

    def run(self):
        try:
            found = self.compute(self)
        except Exception as error:  # noqa: BLE001 - as SnapshotQueryTask.run
            self.error = error
        else:
            if not self.cancelled:
                self.deliver(found)
        self.finish()

    def finish(self):
        if not self.over:
            self.over = True
            for callback in self.after:
                callback()


@pytest.fixture
def alone(env, monkeypatch):
    """A GeoJSON of ``count`` features whose widgets read it by themselves, with the real ``LongReads``. ``tasks``: those
    started; ``counts``: the layers counted; ``turns``: refreshes the panels until no task is left, and gives how many
    were run."""
    import contextlib
    import importlib
    names = ("adapters.modules.long_reads", "adapters.qgis.async_query", "adapters.qgis.feature_count")
    long_reads, async_query, feature_count = (importlib.import_module(support.PKG + "." + name) for name in names)
    state = types.SimpleNamespace(tasks=[], counts=[], count=60_000, long_reads=long_reads, now=1000.0,
                                  features=[types.SimpleNamespace(id=lambda key=key: key) for key in range(5)])

    def submit(owner, attribute, _layer, _words, compute, deliver, quiet=False):
        task = Task(compute, deliver, state.features)
        state.tasks.append(task)
        setattr(owner, attribute, types.SimpleNamespace(cancel=task.cancel))
        return task
    monkeypatch.setattr(async_query, "submit_query", submit)
    monkeypatch.setattr(long_reads, "time", types.SimpleNamespace(sleep=lambda _seconds: None,
                                                                  monotonic=lambda: state.now))
    monkeypatch.setattr(long_reads, "QTimer", Mock(), raising=False)
    monkeypatch.setattr(feature_count, "features_to_read", lambda layer: state.counts.append(layer.id()) or state.count)
    monkeypatch.setattr(env.module, "QgsFeatureRequest", lambda request=None: request)
    env.layer.providerType = lambda: "ogr"
    env.layer.dataProvider = lambda: types.SimpleNamespace(storageType=lambda: "GeoJSON")
    env.layer.getFeatures = Mock(side_effect=AssertionError("read on the thread of the interface"))
    for name in ("_range_shown", "_range_colors"):  # no map
        monkeypatch.setattr(env.driver, name, lambda *args: args[-1] if len(args) > 1 else None)
    env.driver.facets = types.SimpleNamespace(
        turn=Mock(), forget=Mock(), reads=long_reads.LongReads(env.driver.read_over), in_tasks=contextlib.nullcontext,
        of=lambda _host: None, alone=lambda _row: None)

    def turns(most=12):
        env.driver.refresh_stats()
        for done in range(most):
            left = [task for task in state.tasks if not task.over]
            if not left:
                return done
            left[0].run()
            env.driver.refresh_stats()
        return most
    state.turns = turns
    return state


def stat(key, aggregate):
    return dict(id=key, kind="stat", layer_id="L", layer_name="layer", aggregate=aggregate, field="n", title="",
                scope="layer")


@pytest.mark.parametrize("count, in_task", [(50_000, False), (50_001, True), (-1, True), (1_000_001, False)])
def test_a_widget_that_reads_a_long_layer_by_itself_has_a_task_read_it(env, alone, count, in_task):
    """Past 1 000 000 features, it does not read it at all, as before."""
    alone.count, read = count, []
    env.adapter.range_reading = Mock(side_effect=lambda widget, ahead=None: read.append(
        ahead("request", lambda features: [feature.id() for feature in features]) if ahead else "at once") or None)
    host = Host("module_m1", [env.row])
    env.driver.add_host(host)
    env.driver.refresh_stats()
    assert env.driver.loads("module_m1") is in_task and len(alone.tasks) == in_task
    assert alone.turns() == in_task and not env.driver.loads("module_m1")
    assert read == ([[0, 1, 2, 3, 4]] if in_task else ["at once"])


@pytest.mark.parametrize("nothing", ["no value", "no feature there", "failed"])
@pytest.mark.parametrize("aggregates", [("mean",), ("min", "max"), ("mean", "min", "max")])
def test_widgets_that_read_nothing_are_not_read_again_for_ever(env, alone, aggregates, nothing):
    """2026-12-28: the lowest and the highest value of an empty field, or of a part of the map without a feature: none
    was kept, and each of the two had the other one read again, without an end."""
    if nothing == "no feature there":
        alone.features = ()

    def stat_value(_row, ahead=None, **_options):
        def gather(features):
            found = [None for _feature in features]
            if nothing == "failed":
                raise TimeoutError("Feature fetch timed out")
            return found
        assert ahead("request", gather) in (None, [None] * len(alone.features))
        return None  # as ``_Series`` says of no number
    env.adapter.stat_value = Mock(side_effect=stat_value)
    host = Host("module_m1", [stat(f"s{number}", name) for number, name in enumerate(aggregates)])
    env.driver.add_host(host)
    assert alone.turns() == len(aggregates) == len(alone.tasks)
    assert {task.error is None for task in alone.tasks} == {nothing != "failed"} and not env.driver.loads("module_m1")
    assert {call.args for call in host.set_value.call_args_list} == {(f"s{n}", "None") for n in range(len(aggregates))}
    env.layer.dataChanged.emit()
    assert alone.turns() == len(aggregates), "the layer changed: it may have a value now"


def test_a_figure_that_could_not_be_read_comes_back(env, alone):
    """2026-12-28: a file held for a second left its widgets without a figure until the layer changed."""
    held = [True]

    def read(_row, ahead=None, **_options):
        def gather(features):
            if held:
                raise OSError("held by another program")
            return float(len(list(features)))
        return ahead("request", gather)
    env.adapter.stat_value = env.adapter.range_reading = Mock(side_effect=read)
    host = Host("module_m1", [stat("s", "mean"), env.row])
    env.driver.add_host(host)
    assert alone.turns() == 2 and host.set_value.call_args.args == ("s", "None")
    held.clear()
    alone.now += 5
    assert alone.turns() == 0, "not at each refresh"
    alone.now += 30
    assert alone.turns() == 2 and host.set_value.call_args.args == ("s", "5.0") and not env.driver.loads("module_m1")
    assert host.set_bars.call_args.args == (env.row["id"], 5.0)
    alone.now += 1000
    assert alone.turns() == 0


def test_a_long_layer_is_counted_once_for_all_that_wait_for_it(env, alone):
    """A filtered GeoPackage GDAL cannot count in time took up to a second, for each widget and at each refresh."""
    env.adapter.stat_value = Mock(side_effect=lambda _row, ahead=None, **_options: float(len(ahead("request", list))))
    env.driver.add_host(Host("module_m1", [env.row] + [stat(name, name) for name in ("mean", "min", "max")]))
    env.adapter.range_reading = Mock(side_effect=lambda widget, ahead=None: ahead("request", list) and None)
    assert alone.turns() == 4 and alone.counts == ["L"]
    env.layer.dataChanged.emit()
    alone.turns()
    assert alone.counts == ["L", "L"]
    env.layer.subsetString = lambda: "n > 3"
    alone.turns()
    assert alone.counts == ["L"] * 3
