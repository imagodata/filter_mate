"""Filtrer of a panel takes the choice a chart shows; the choice it applied stays a criterion (PR 3)."""
import importlib
import types

import pytest

from . import test_module_tab_qt as support

QtCore = support.QtCore
QTest = importlib.import_module(support.BINDING + ".QtTest").QTest
pytestmark = pytest.mark.unit
BARS = [dict(value="a", count=3, others=False), dict(value="b", count=2, others=False)]
PICK_A = dict(values=["a"], others=False, named=["a", "b"])
real_qt = support.real_qt
host = support.host
passes = support.passes


def chart_row(**change):
    row = support.kinds.get("chart").make(dict(id="m1.w1", kind="chart", layer_id="L", layer_name="Layer",
                                               title="Chart", field="f"))
    return dict(row, **change)


def chart_module(**change):
    module = support.model.make_module([], "Charts")
    return support.model.with_row([module], "m1", chart_row(**change))[0]


def shown(tab):
    tab.resize(500, 300)
    tab.set_bars("m1.w1", BARS)
    tab.show()
    support._APP.processEvents()
    return tab


def click(chart, index, control=False):
    modifier = QtCore.Qt.KeyboardModifier.ControlModifier if control else QtCore.Qt.KeyboardModifier.NoModifier
    QTest.mouseClick(chart, QtCore.Qt.MouseButton.LeftButton, modifier, chart.bar_rects()[index].center().toPoint())


@pytest.fixture
def layer(monkeypatch):
    """The layer of the chart as the rows of a panel find it, with its field ``f`` (``fields`` to change)."""
    rows = importlib.import_module(support.PKG + ".adapters.modules.rows")
    found = types.SimpleNamespace(names={"f"}, id=lambda: "L")
    found.fields = lambda: types.SimpleNamespace(lookupField=lambda name: 0 if name in found.names else -1)
    monkeypatch.setattr(rows, "layer_of", lambda row, project=None: found)
    # QGIS is replaced in these tests: the words of a memory layer's filter, as QgsExpression quotes them.
    monkeypatch.setattr(rows, "quote_field", lambda name: '"' + name.replace('"', '""') + '"')
    monkeypatch.setattr(rows, "value_quoter", lambda _layer: lambda value: "'" + str(value).replace("'", "''") + "'")
    return found


def panel(passes, **change):
    passes.state.data = [chart_module(**change)]
    passes.ctrl.reload()
    return shown(passes.ctrl.tab("m1"))


@pytest.fixture
def filters(monkeypatch):
    """Whether the choice a chart applied filters its layer now, as the test says."""
    widgets = importlib.import_module(support.PKG + ".adapters.agent.agent_widgets")
    state = types.SimpleNamespace(now=True)
    monkeypatch.setattr(widgets, "filters_now", lambda row: state.now and bool(row.get("applied_pick")))
    return state


def test_a_panel_of_a_chart_alone_can_be_filtered(passes, layer):
    panel(passes)
    passes.ctrl.section_opened("module_m1")
    assert passes.ctrl.action_states()["filter"] is True


def test_filtrer_takes_the_choice_the_chart_shows_without_building_it_again(passes, layer):
    tab = panel(passes)
    control = tab.control("m1.w1")
    click(control.chart, 0)
    assert passes.ctrl.run("m1", "filter", confirmed=True) is None
    (run,) = passes.made
    assert run.module["rows"][0]["applied_pick"] == dict(values=["a"], named=["a", "b"], others=False)
    assert passes.state.data[0]["rows"][0]["applied_pick"] == run.module["rows"][0]["applied_pick"]
    assert tab.control("m1.w1") is control and control.chart.bars == BARS and tab.picks() == {"m1.w1": PICK_A}


def test_a_project_read_takes_out_a_choice_no_applied_condition_holds(passes, layer):
    tab = panel(passes, applied_pick=PICK_A)
    assert tab.picks() == {}  # read from the project, no applied condition held it
    assert "applied_pick" not in passes.state.data[0]["rows"][0]
    passes.ctrl.run("m1", "filter", confirmed=True)
    assert "applied_pick" not in passes.made[0].module["rows"][0]


@pytest.mark.parametrize("change, names, said", [
    (dict(scope="extent"), {"f"}, "Direct filtering is available for field charts outside the map extent scope."),
    ({}, set(), "The chart field is no longer available."),
])
def test_a_choice_no_condition_can_say_is_refused_in_the_dashboard_words(passes, layer, change, names, said):
    tab = panel(passes, **change)
    layer.names = names
    click(tab.control("m1.w1").chart, 1)
    writes = passes.state.writes
    assert passes.ctrl.run("m1", "filter", confirmed=True) is None
    assert passes.made == [] and passes.state.writes == writes
    assert tab._status.text() == said and tab._status.property("error") is True


def test_a_project_read_keeps_a_choice_its_applied_conditions_hold(passes, layer):
    applied = {"L": {"print": "0" * 16, "conditions": ["\"f\" IN ('a')"]}}
    passes.state.data = [dict(chart_module(applied_pick=PICK_A), applied=applied)]
    passes.ctrl.reload()
    tab = shown(passes.ctrl.tab("m1"))
    assert tab.picks() == {"m1.w1": PICK_A} and tab.control("m1.w1").chart.highlighted() == [0]
    assert passes.state.data[0]["rows"][0]["applied_pick"] == dict(values=["a"], named=["a", "b"], others=False)


def test_a_selection_elsewhere_keeps_an_applied_choice_and_takes_back_what_waits(passes, layer, filters):
    applied = {"L": {"print": "0" * 16, "conditions": ["\"f\" IN ('a')"]}}
    passes.state.data = [dict(chart_module(applied_pick=PICK_A), applied=applied)]
    passes.ctrl.reload()
    tab = shown(passes.ctrl.tab("m1"))
    chart = tab.control("m1.w1").chart
    click(chart, 1, control=True)
    assert tab.picks()["m1.w1"]["values"] == ["a", "b"]
    tab.clear_picks("L")
    assert tab.picks() == {"m1.w1": PICK_A}  # the change waiting for Filtrer goes, the criterion stays
    filters.now = False  # an Unfilter took it back: a choice that waits again
    tab.clear_picks("L")
    assert tab.picks() == {}


def test_undo_redo_and_unfilter_show_the_choice_the_row_applies(passes, layer):
    applied = {"L": {"print": "0" * 16, "conditions": ["\"f\" IN ('a')"]}}
    passes.state.data = [dict(chart_module(applied_pick=PICK_A), applied=applied)]
    passes.ctrl.reload()
    tab = shown(passes.ctrl.tab("m1"))
    tab.control("m1.w1").clear_pick()  # a selection the layer took while its filter changed
    tab.set_module(dict(passes.state.data[0], applied={}))  # what an Unfilter or an Undo leaves
    assert tab.picks() == {"m1.w1": PICK_A}
    click(tab.control("m1.w1").chart, 1)
    tab.set_module(dict(passes.state.data[0], applied={}))  # nothing applied changed: the choice made stays
    assert tab.picks()["m1.w1"]["values"] == ["b"]
