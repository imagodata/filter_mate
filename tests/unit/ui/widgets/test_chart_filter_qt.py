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
APPLIED_A = {"L": {"print": "0" * 16, "conditions": ["\"f\" IN ('a')"], "base": ""}}
APPLIED_B = {"L": {"print": "1" * 16, "conditions": ["\"f\" IN ('b')"], "base": ""}}
real_qt = support.real_qt
host = support.host
passes = support.passes


def chart_row(**change):
    row = support.kinds.get("chart").make(dict(id="m1.w1", kind="chart", layer_id="L", layer_name="Layer",
                                               title="Chart", field="f"))
    return dict(row, **change)


def chart_module(**change):
    module = support.model.make_module([], "Charts")
    module = support.model.with_row([module], "m1", chart_row(**change))[0]
    settings = importlib.import_module(support.PKG + ".core.modules.apply_plan").settings
    return dict(module, applied_settings=settings(dict(module, rows=[])))  # as a panel created applies nothing


def applied_module():
    """A panel whose chart applied ``PICK_A``, as its pass saved it."""
    module = chart_module(applied_pick=PICK_A)
    settings = importlib.import_module(support.PKG + ".core.modules.apply_plan").settings
    return dict(module, applied=APPLIED_A, applied_settings=settings(module))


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
    # ``origin``: QgsFields.FieldOrigin of ``f`` (1: the provider's); ``type``: its QVariant type (10: a text).
    found = types.SimpleNamespace(names={"f"}, id=lambda: "L", origin=1, type=10, gone=False)
    found.fields = lambda: types.SimpleNamespace(
        lookupField=lambda name: 0 if name in found.names else -1, fieldOrigin=lambda _index: found.origin,
        at=lambda _index: types.SimpleNamespace(type=lambda: found.type))
    monkeypatch.setattr(rows, "layer_of", lambda row, project=None: None if found.gone else found)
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
    writes = passes.state.writes
    assert passes.ctrl.run("m1", "filter", confirmed=True) is None
    (run,) = passes.made
    assert run.module["rows"][0]["applied_pick"] == dict(values=["a"], named=["a", "b"], others=False)
    assert "applied_pick" not in run.rows_before[0]  # what Undo hands back
    # Not saved before its pass is done (review 9): one save, with the result
    assert passes.state.writes == writes and "applied_pick" not in passes.state.data[0]["rows"][0]
    run.finish(applied=APPLIED_A)
    assert passes.state.writes == writes + 1 and passes.state.data[0]["applied"] == APPLIED_A
    assert passes.state.data[0]["rows"][0]["applied_pick"] == run.module["rows"][0]["applied_pick"]
    assert tab.control("m1.w1") is control and control.chart.bars == BARS and tab.picks() == {"m1.w1": PICK_A}


@pytest.mark.parametrize("ending", ["refused", "failed", "canceled", "not started", "raised"])
def test_a_choice_whose_pass_is_not_done_is_not_kept_and_still_waits(passes, layer, monkeypatch, ending):
    panel_pass = importlib.import_module(support.PKG + ".adapters.modules.panel_pass")
    tab = panel(passes)
    click(tab.control("m1.w1").chart, 0)
    if ending == "not started":
        monkeypatch.setattr(support._Pass, "start", lambda self: False)
    elif ending == "raised":
        monkeypatch.setattr(support._Pass, "start", lambda self: (_ for _ in ()).throw(RuntimeError("no layer")))
    passes.ctrl.run("m1", "filter", confirmed=True)
    if ending == "refused":
        passes.made[0].finish(error="The filter was refused by Layer.", applied={})
    elif ending == "failed":
        passes.made[0].finish(error="The project layers changed during filtering.",
                              reason=(panel_pass.LAYERS_CHANGED,))
    elif ending == "canceled":
        passes.made[0].finish(error=panel_pass.CANCELED, reason=(panel_pass.CANCELED,))
    assert "applied_pick" not in passes.state.data[0]["rows"][0] and passes.state.data[0]["applied"] == {}
    assert tab.picks() == {"m1.w1": PICK_A}  # it lives in the chart only, as a choice that waits
    tab.set_status("", False)
    passes.ctrl.refresh_status()
    assert tab._status.text() == "Changes to apply · click Filter"


def test_a_choice_that_waits_is_a_change_to_apply_and_one_that_selects_is_not(passes, layer):
    tab = panel(passes)
    passes.ctrl.refresh_status()
    assert tab._status.text() == ""
    click(tab.control("m1.w1").chart, 0)
    passes.ctrl.refresh_status()
    assert tab._status.text() == "Changes to apply · click Filter"
    click(tab.control("m1.w1").chart, 0)  # clicked again: no choice
    passes.ctrl.refresh_status()
    assert tab._status.text() == ""
    tab = panel(passes, scope="extent")
    click(tab.control("m1.w1").chart, 0)
    passes.ctrl.refresh_status()
    assert tab._status.text() == "Direct filtering is available for field charts outside the map extent scope."


def runner_steps(passes, monkeypatch, *steps):
    """Undo and Redo give back, one after the other, the steps ``(applied, charts)`` as the runner records them."""
    runner = importlib.import_module(support.PKG + ".adapters.modules.runner")
    given = list(steps)

    def replay(module_id, project=None):
        applied, charts = given.pop(0)
        return runner.RunReport(applied=applied, settings=None, stages=None, charts=charts)
    monkeypatch.setattr(runner, "undo", replay)
    monkeypatch.setattr(runner, "redo", replay)
    return runner


def test_undo_and_redo_put_back_the_choice_of_the_step_they_go_to(passes, layer, monkeypatch):
    """Filter A, click B, Filter B, Undo: the layer and the chart at A; Redo: B; Undo of the first pass: none."""
    tab = panel(passes)
    control = tab.control("m1.w1")
    click(control.chart, 0)
    passes.ctrl.run("m1", "filter", confirmed=True)
    passes.made[0].finish(applied=APPLIED_A)
    after_a = passes.state.data[0]["rows"]
    click(control.chart, 1)
    passes.ctrl.run("m1", "filter", confirmed=True)
    passes.made[1].finish(applied=APPLIED_B)
    after_b = passes.state.data[0]["rows"]
    assert after_b[0]["applied_pick"]["values"] == ["b"]
    runner_steps(passes, monkeypatch, (APPLIED_A, after_a), (APPLIED_B, after_b),
                 (APPLIED_A, after_a), ({}, passes.made[0].rows_before))
    passes.ctrl.run("m1", "undo")
    assert passes.state.data[0]["rows"][0]["applied_pick"]["values"] == ["a"]
    assert tab.control("m1.w1") is control and control.chart.highlighted() == [0] and control.chart.bars == BARS
    passes.ctrl.run("m1", "redo")
    assert passes.state.data[0]["rows"][0]["applied_pick"]["values"] == ["b"] and control.chart.highlighted() == [1]
    passes.ctrl.run("m1", "undo")
    passes.ctrl.run("m1", "undo")
    assert "applied_pick" not in passes.state.data[0]["rows"][0] and tab.picks() == {}
    assert len(passes.made) == 2


def test_unfilter_takes_the_choice_back_in_the_same_save(passes, layer, monkeypatch):
    tab = panel(passes)
    click(tab.control("m1.w1").chart, 0)
    passes.ctrl.run("m1", "filter", confirmed=True)
    passes.made[0].finish(applied=APPLIED_A)
    runner = importlib.import_module(support.PKG + ".adapters.modules.runner")
    module = passes.state.data[0]
    released = runner.RunReport(applied={}, settings="0123456789abcdef",
                                charts=[dict(module["rows"][0], applied_pick=None)])
    monkeypatch.setattr(runner, "unfilter", lambda module, project=None: released)
    writes = passes.state.writes
    passes.ctrl.run("m1", "unfilter")
    assert passes.state.writes == writes + 1 and passes.state.data[0]["applied"] == {}
    assert "applied_pick" not in passes.state.data[0]["rows"][0] and tab.picks() == {}


def test_a_copy_of_the_panel_applies_none_of_its_choices(passes, layer):
    passes.state.data = [dict(chart_module(applied_pick=PICK_A), applied=APPLIED_A)]
    passes.ctrl.reload()
    passes.ctrl.create("Copy", source_id="m1")
    assert passes.state.data[1]["applied"] == {} and "applied_pick" not in passes.state.data[1]["rows"][0]
    assert passes.state.data[0]["rows"][0]["applied_pick"] == PICK_A


@pytest.mark.parametrize("change, kept", [
    (dict(title="Kinds", shape="pie", label_expression='"f" || \'!\''), True),
    (dict(field="g"), False), (dict(scope="layer"), False), (dict(mode="histogram", field="n"), False),
])
def test_a_chart_edited_keeps_its_choice_only_with_the_same_condition(passes, layer, monkeypatch, change, kept):
    passes.state.data = [applied_module()]
    passes.ctrl.reload()
    rows = importlib.import_module(support.PKG + ".adapters.modules.rows")
    edited = {key: value for key, value in chart_row(**change).items() if key != "applied_pick"}
    monkeypatch.setattr(rows, "create_row", lambda *args, **kwargs: dict(edited, id="m1.w9"))
    passes.ctrl.save_widget("m1", {"kind": "chart"}, "m1.w1")
    saved = passes.state.data[0]
    assert (saved["rows"][0].get("applied_pick") == PICK_A) is kept
    passes.ctrl.refresh_status()
    tab = passes.ctrl.tab("m1")
    # Else the condition it left on the layer is a change to apply: the next Filter takes it back
    assert ("Changes to apply" in tab._status.text()) is not kept
    if not kept:
        assert tab.picks() == {}  # built again: no choice shown
        passes.ctrl.run("m1", "filter", confirmed=True)
        assert "applied_pick" not in passes.made[0].module["rows"][0]


def test_a_project_read_takes_out_a_choice_no_applied_condition_holds(passes, layer):
    tab = panel(passes, applied_pick=PICK_A)
    assert tab.picks() == {}  # read from the project, no applied condition held it
    assert "applied_pick" not in passes.state.data[0]["rows"][0]
    passes.ctrl.run("m1", "filter", confirmed=True)
    assert "applied_pick" not in passes.made[0].module["rows"][0]


@pytest.mark.parametrize("change, layer_change, said", [
    (dict(scope="extent"), {}, "Direct filtering is available for field charts outside the map extent scope."),
    ({}, dict(names=set()), "The chart field is no longer available."),
    ({}, dict(gone=True), "The chart field is no longer available."),
    ({}, dict(origin=2), "This chart choice cannot be saved as a filter."),  # a joined field
    ({}, dict(origin=4), "This chart choice cannot be saved as a filter."),  # an expression field
    ({}, dict(type=16), "This chart choice cannot be saved as a filter."),  # a date and time
    ({}, dict(type=15), "This chart choice cannot be saved as a filter."),  # a time
])
def test_a_choice_no_condition_can_say_stays_a_selection_and_filtrer_takes_the_rest(passes, layer, change,
                                                                                  layer_change, said):
    tab = panel(passes, **change)
    for name, value in layer_change.items():
        setattr(layer, name, value)
    click(tab.control("m1.w1").chart, 1)
    assert passes.ctrl.run("m1", "filter", confirmed=True) is None
    (run,) = passes.made  # the panel is filtered: the choice holds nothing back
    assert "applied_pick" not in run.module["rows"][0] and tab.picks()["m1.w1"]["values"] == ["b"]
    run.finish()
    passes.ctrl.refresh_status()
    assert said in tab._status.text() and not tab._status.property("error")  # its click selects, said once


def test_a_date_in_categories_is_a_choice_filtrer_takes(passes, layer):
    tab = panel(passes)
    layer.type = 14  # a date: its ISO text finds its features again
    click(tab.control("m1.w1").chart, 1)
    passes.ctrl.run("m1", "filter", confirmed=True)
    assert passes.made[0].module["rows"][0]["applied_pick"]["values"] == ["b"]


def test_a_chart_whose_layer_is_gone_keeps_its_choice_and_holds_back_nothing(passes, layer, monkeypatch):
    layer.gone = True
    monkeypatch.setattr(support.controller_module.store, "layer_of", lambda row, project=None: None)
    applied = {"L": {"print": "0" * 16, "conditions": ["\"f\" IN ('a')"]}}
    passes.state.data = [dict(chart_module(applied_pick=PICK_A), applied=applied)]
    passes.ctrl.reload()  # missing when the project opens again
    tab = shown(passes.ctrl.tab("m1"))
    assert passes.state.data[0]["rows"][0]["applied_pick"] == PICK_A
    passes.ctrl.run("m1", "filter", confirmed=True)
    (run,) = passes.made
    assert run.module["rows"][0]["applied_pick"] == PICK_A and not tab._status.property("error")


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


def test_a_chart_shows_the_choice_its_row_applies_once_it_changed_and_keeps_a_selection_otherwise(passes, layer):
    applied = {"L": {"print": "0" * 16, "conditions": ["\"f\" IN ('a')"]}}
    passes.state.data = [dict(chart_module(applied_pick=PICK_A), applied=applied)]
    passes.ctrl.reload()
    tab = shown(passes.ctrl.tab("m1"))
    click(tab.control("m1.w1").chart, 1)
    tab.set_module(dict(passes.state.data[0], applied={}))  # what it applies did not change: the choice made stays
    assert tab.picks()["m1.w1"]["values"] == ["b"]
    unfiltered = dict(passes.state.data[0], applied={})
    unfiltered["rows"] = [{key: value for key, value in unfiltered["rows"][0].items() if key != "applied_pick"}]
    tab.set_module(unfiltered)  # an Unfilter took its choice back
    assert tab.picks() == {}


def test_undo_of_a_panel_that_applies_by_itself_gives_back_its_rows_with_the_choice_of_its_chart(passes, layer,
                                                                                               monkeypatch):
    """The rows of a step are handed back only when they give the criteria it restored: the choice of its chart
    counts in them (review 7)."""
    settings = importlib.import_module(support.PKG + ".core.modules.apply_plan").settings
    module = support.model.with_row([support.module()], "m1", chart_row(id="m1.w3"))[0]
    passes.state.data = [dict(module, applied_settings=settings(dict(module, rows=[])))]
    passes.ctrl.reload()
    tab = passes.ctrl.tab("m1")
    tab.set_bars("m1.w3", BARS)
    tab.resize(500, 600)
    tab.show()
    support._APP.processEvents()
    steps = []
    for low, index, applied in ((5, 0, APPLIED_A), (7, 1, APPLIED_B)):
        tab.control("m1.w2").low.setValue(low)
        click(tab.control("m1.w3").chart, index)
        passes.ctrl.run("m1", "filter", confirmed=True)
        run = passes.made[-1]
        steps.append(dict(applied=applied, settings=settings(run.module), rows=run.module["rows"],
                          charts=[row for row in run.module["rows"] if row["kind"] == "chart"]))
        run.finish(applied=applied, settings=steps[-1]["settings"])
    passes.ctrl.save(support.model.changed_module(passes.ctrl.modules(), "m1", auto=True))
    runner = importlib.import_module(support.PKG + ".adapters.modules.runner")
    monkeypatch.setattr(runner, "undo", lambda module_id, project=None: runner.RunReport(stages=None, **steps[0]))
    passes.ctrl.run("m1", "undo")
    module = passes.state.data[0]
    assert module["rows"][1]["low"] == 5 and module["rows"][2]["applied_pick"]["values"] == ["a"]
    assert module["applied_settings"] == settings(module) and tab.control("m1.w2").low.value() == 5
    assert tab.control("m1.w3").chart.highlighted() == [0]
    passes.ctrl.refresh_status()
    assert "Changes to apply" not in tab._status.text() and len(passes.made) == 2
