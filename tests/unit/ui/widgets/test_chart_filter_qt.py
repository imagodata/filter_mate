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


def test_a_panel_says_that_its_layers_are_being_read(passes, layer, monkeypatch):
    """2026-12-27: a long layer is read in a task, and the panel shows the figures of before meanwhile."""
    tab, reading = panel(passes), [True]
    monkeypatch.setattr(passes.ctrl._driver, "loads", lambda host_id: host_id == tab.host_id() and reading[0],
                        raising=False)
    passes.ctrl.refresh_status()
    assert tab._status.text() == "Loading values…" and tab._status.isVisibleTo(tab)
    reading[0] = False
    passes.ctrl.refresh_status()
    assert tab._status.text() == ""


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
    monkeypatch.setattr(runner, "unfilter", lambda module, **_asked: released)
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


def test_the_writes_of_a_pass_keep_the_choice_a_chart_applied(passes, layer, filters, monkeypatch):
    """19/12/2026: a pass first writes the layer without the conditions of its panel, QGIS empties the selection; the
    bar applied went, and the next Filtrer took it out of the filter. Nobody chose anything there."""
    applied = {"L": {"print": "0" * 16, "conditions": ["\"f\" IN ('a')"]}}
    passes.state.data = [dict(chart_module(applied_pick=PICK_A), applied=applied)]
    passes.ctrl.reload()
    tab = shown(passes.ctrl.tab("m1"))
    chart = tab.control("m1.w1").chart
    runner = importlib.import_module(support.PKG + ".adapters.modules.runner")
    monkeypatch.setattr(runner, "_ACTIVE", True)
    filters.now = False  # the layer written without the conditions of the panel, at the start of its pass
    tab.clear_picks("L")
    assert tab.picks() == {"m1.w1": PICK_A} and chart.highlighted() == [0]  # the choice applied stays shown
    click(chart, 1, control=True)  # a click that waits for Filtrer: the writes of a pass take it back, as before
    tab.clear_picks("L")
    assert tab.picks() == {}
    chart.set_picked(PICK_A)
    monkeypatch.setattr(runner, "_ACTIVE", False)
    tab.clear_picks("L")
    assert tab.picks() == {}  # no pass: a filter that no longer holds the choice, as after Unfilter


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
    passes.ctrl.set_direct(True)  # « Filter directly » of the dock
    runner = importlib.import_module(support.PKG + ".adapters.modules.runner")
    monkeypatch.setattr(runner, "undo", lambda module_id, project=None: runner.RunReport(stages=None, **steps[0]))
    passes.ctrl.run("m1", "undo")
    module = passes.state.data[0]
    assert module["rows"][1]["low"] == 5 and module["rows"][2]["applied_pick"]["values"] == ["a"]
    assert module["applied_settings"] == settings(module) and tab.control("m1.w2").low.value() == 5
    assert tab.control("m1.w3").chart.highlighted() == [0]
    passes.ctrl.refresh_status()
    assert "Changes to apply" not in tab._status.text() and len(passes.made) == 2


def automatic(passes, monkeypatch, **change):
    """A panel of a chart that applies by itself; its layers hold what it applied (``runner.state_of``)."""
    runner = importlib.import_module(support.PKG + ".adapters.modules.runner")
    monkeypatch.setattr(runner, "state_of", lambda module, project=None: "applied" if module.get("applied") else "none")
    tab = panel(passes, **change)
    passes.ctrl.set_direct(True)  # « Filter directly » of the dock
    return tab


def pause():
    """The pause of the rows of a panel that applies by itself, and a little more."""
    QTest.qWait(support.controller_module.APPLY_DELAY_MS + 150)


def finish(run, applied):
    """The pass is done: what it applied, with the settings of the choices it took."""
    settings = importlib.import_module(support.PKG + ".core.modules.apply_plan").settings
    run.finish(applied=applied, settings=settings(run.module))


def test_a_bar_clicked_in_a_panel_that_applies_by_itself_filters_after_the_pause(passes, layer, monkeypatch):
    tab = automatic(passes, monkeypatch)
    chart = tab.control("m1.w1").chart
    click(chart, 0)
    click(chart, 1, control=True)  # close together: one pass
    support._APP.processEvents()
    assert not passes.made  # after the pause of the other rows, not at once
    pause()
    (run,) = passes.made
    assert run.module["rows"][0]["applied_pick"]["values"] == ["a", "b"]
    finish(run, APPLIED_A)
    pause()
    assert len(passes.made) == 1 and passes.state.data[0]["rows"][0]["applied_pick"]["values"] == ["a", "b"]
    click(chart, 1, control=True)
    click(chart, 0, control=True)  # clicked again: no choice, the pass takes its condition back
    pause()
    assert len(passes.made) == 2 and "applied_pick" not in passes.made[1].module["rows"][0]
    finish(passes.made[1], {})
    assert "applied_pick" not in passes.state.data[0]["rows"][0] and passes.ctrl._feedback is None


def test_a_click_back_to_what_is_applied_runs_nothing(passes, layer, monkeypatch):
    tab = automatic(passes, monkeypatch)
    chart = tab.control("m1.w1").chart
    click(chart, 0)
    pause()
    finish(passes.made[0], APPLIED_A)
    click(chart, 1)
    click(chart, 0)  # back to the applied choice in the pause: nothing new for the layers
    pause()
    assert len(passes.made) == 1


@pytest.mark.parametrize("change, layer_change", [
    ({}, None), (dict(scope="extent"), {}), ({}, dict(origin=4)), ({}, dict(type=16)), ({}, dict(names=set())),
])
def test_a_click_that_selects_or_a_panel_without_the_option_runs_nothing(passes, layer, monkeypatch, change,
                                                                          layer_change):
    if layer_change is None:  # a panel without the option: Filter, as before
        tab = panel(passes, **change)
    else:
        tab = automatic(passes, monkeypatch, **change)
        for name, value in layer_change.items():
            setattr(layer, name, value)
    click(tab.control("m1.w1").chart, 1)
    pause()
    assert not passes.made and tab.picks()["m1.w1"]["values"] == ["b"]


def chart_and_range(passes, monkeypatch):
    """A panel that applies by itself, with a range (``m1.w2``) and a chart (``m1.w3``)."""
    runner = importlib.import_module(support.PKG + ".adapters.modules.runner")
    monkeypatch.setattr(runner, "state_of", lambda module, project=None: "applied" if module.get("applied") else "none")
    settings = importlib.import_module(support.PKG + ".core.modules.apply_plan").settings
    module = support.model.with_row([support.module()], "m1", chart_row(id="m1.w3"))[0]
    passes.state.data = [dict(module, applied_settings=settings(dict(module, rows=[])), auto=True)]
    passes.ctrl.reload()
    tab = passes.ctrl.tab("m1")
    tab.set_bars("m1.w3", BARS)
    tab.resize(500, 600)
    tab.show()
    support._APP.processEvents()
    return tab


def test_the_pass_of_another_row_takes_the_choice_its_chart_shows(passes, layer, monkeypatch):
    tab = chart_and_range(passes, monkeypatch)
    click(tab.control("m1.w3").chart, 1)
    tab.control("m1.w2").low.setValue(5)
    tab.control("m1.w2").flush()
    support._APP.processEvents()
    (run,) = passes.made  # the range asks at once, with the choice of the chart
    assert run.module["rows"][1]["low"] == 5 and run.module["rows"][2]["applied_pick"]["values"] == ["b"]
    finish(run, APPLIED_B)
    pause()
    assert len(passes.made) == 1 and passes.state.data[0]["rows"][2]["applied_pick"]["values"] == ["b"]


def test_a_bar_clicked_during_the_pass_stays_shown_and_its_pass_follows_once(passes, layer, monkeypatch):
    tab = automatic(passes, monkeypatch)
    chart = tab.control("m1.w1").chart
    click(chart, 0)
    pause()
    (first,) = passes.made
    assert not tab.values.isEnabled()  # its own panel is busy: clicked where it is placed (FILTERING, a tab)
    chart._choose(dict(PICK_A, values=["b"]))  # during the pass: the last gesture
    pause()
    assert len(passes.made) == 1
    finish(first, APPLIED_A)  # its result applied a: the chart still shows b
    assert passes.state.data[0]["rows"][0]["applied_pick"]["values"] == ["a"] and chart.highlighted() == [1]
    support._APP.processEvents()
    assert len(passes.made) == 2 and passes.made[1].module["rows"][0]["applied_pick"]["values"] == ["b"]
    finish(passes.made[1], APPLIED_B)
    pause()
    assert len(passes.made) == 2 and chart.highlighted() == [1]


def test_a_bar_clicked_during_a_failed_pass_is_applied_after_it(passes, layer, monkeypatch):
    panel_pass = importlib.import_module(support.PKG + ".adapters.modules.panel_pass")
    tab = automatic(passes, monkeypatch)
    chart = tab.control("m1.w1").chart
    click(chart, 0)
    pause()
    chart._choose(dict(PICK_A, values=["b"]))  # during the pass, where it is placed
    passes.made[0].finish(error="The project layers changed during filtering.", reason=(panel_pass.LAYERS_CHANGED,))
    support._APP.processEvents()
    assert len(passes.made) == 2 and passes.made[1].module["rows"][0]["applied_pick"]["values"] == ["b"]


def test_a_bar_clicked_during_a_canceled_pass_waits_for_filter(passes, layer, monkeypatch):
    panel_pass = importlib.import_module(support.PKG + ".adapters.modules.panel_pass")
    tab = automatic(passes, monkeypatch)
    chart = tab.control("m1.w1").chart
    click(chart, 0)
    pause()
    chart._choose(dict(PICK_A, values=["b"]))  # during the pass, where it is placed
    passes.made[0].finish(error=panel_pass.CANCELED, reason=(panel_pass.CANCELED,))
    pause()
    assert len(passes.made) == 1 and tab.picks()["m1.w1"]["values"] == ["b"]
    assert "applied_pick" not in passes.state.data[0]["rows"][0]
    tab.set_status("", False)
    passes.ctrl.refresh_status()
    assert tab._status.text() == "Changes to apply · click Filter"


def test_a_bar_clicked_follows_the_rules_of_the_other_rows(passes, layer, monkeypatch):
    """No pass during the editing session of the panel; after FILTERING is free; Filter for large targets."""
    tab = automatic(passes, monkeypatch)
    chart = tab.control("m1.w1").chart
    ctrl = passes.ctrl
    monkeypatch.setattr(ctrl, "_panel_editing", lambda host: True)
    click(chart, 0)
    pause()
    assert not passes.made
    monkeypatch.setattr(ctrl, "_panel_editing", lambda host: False)
    passes.dock._filtering_in_progress = True
    click(chart, 1)
    pause()
    assert not passes.made and ctrl._auto_timer.isActive()
    passes.dock._filtering_in_progress = False
    monkeypatch.setattr(ctrl, "_slow_targets", lambda module: ["Roads"])
    ctrl._auto_apply()
    assert not passes.made and tab._status.text() == "Slow on Roads · click Filter"
    ctrl.refresh_status()
    assert tab._status.text() == "Slow on Roads · click Filter"
    click(chart, 0)  # another choice: no longer the one that was slow
    pause()
    ctrl.refresh_status()
    assert tab._status.text() == "Slow on Roads · click Filter"  # asked again, slow again
    monkeypatch.setattr(ctrl, "_slow_targets", lambda module: [])
    click(chart, 1)
    pause()
    assert len(passes.made) == 1 and passes.made[0].module["rows"][0]["applied_pick"]["values"] == ["b"]


def test_reset_all_takes_back_a_bar_clicked_and_not_applied_and_its_undo_shows_it_again(passes, layer, monkeypatch):
    tab = panel(passes)
    control = tab.control("m1.w1")
    click(control.chart, 0)
    clicked = tab.picks()
    assert clicked["m1.w1"]["values"] == ["a"]
    runner = importlib.import_module(support.PKG + ".adapters.modules.runner")
    asked = []

    def unfilter(module, project=None, rows=None, picks=None, **_asked):
        asked.append(picks)
        return runner.RunReport(applied={}, rows=rows, choices=True, picks={})
    monkeypatch.setattr(runner, "unfilter", unfilter)
    monkeypatch.setattr(runner, "undo", lambda module_id, project=None: runner.RunReport(
        applied={}, stages=None, rows=passes.state.data[0]["rows"], choices=True, picks=asked[0]))
    passes.ctrl.run("m1", "reset")
    assert asked == [clicked] and tab.picks() == {} and control.chart.highlighted() == []
    passes.ctrl.run("m1", "undo")
    assert tab.picks() == clicked and control.chart.highlighted() == [0]
    passes.ctrl.refresh_status()
    assert tab._status.text() == "Changes to apply · click Filter"
