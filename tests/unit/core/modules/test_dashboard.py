"""The dashboard of AGENT (5.1) becomes one custom panel, applying by itself, holding what its widgets applied (PR 5).
"""
import pytest

from core.agent.widgets import dumps, layer_conditions, parse, recomposed
from core.modules import kinds, model, pass_state
from core.modules.apply_plan import settings, steps
from core.modules.cross import fingerprint
from core.modules.dashboard import converted_already, dashboard_panel, stamp

pytestmark = pytest.mark.unit

USER = '"dept" = 31'


def qf(name):
    return '"' + name.replace('"', '""') + '"'


def qv(value):
    return "'" + str(value).replace("'", "''") + "'" if isinstance(value, str) else repr(value)


def dashboard():
    """Three widgets of 5.1 on one layer: a range that filters, a stat, a chart whose choice filters."""
    population = dict(kinds.get("range").make(dict(id="w1", kind="range", layer_id="L", layer_name="Communes",
                                                   field="pop", title="Population"), minimum=0, maximum=1000),
                      low=100)
    count = kinds.get("stat").make(dict(id="w2", kind="stat", layer_id="L", layer_name="Communes", field=""),
                                   aggregate="count")
    kind = dict(kinds.get("chart").make(dict(id="w3", kind="chart", layer_id="L", layer_name="Communes",
                                             field="type"), numeric=False),
                applied_pick={"values": ["urban"]})
    return parse(dumps([population, count, kind]))  # as the project of 5.1 kept them


def held(widgets, base=USER):
    """What the layer of the widgets holds, as the dashboard wrote it: their conditions after the filter of before."""
    own = layer_conditions(widgets, "L", qf, qv)
    subset = recomposed(base, (), own)
    return subset, {"L": {"print": fingerprint(subset), "conditions": own, "base": recomposed(subset, own, ())}}


def test_the_widgets_become_one_panel_that_applies_by_itself_and_holds_what_they_applied():
    widgets = dashboard()
    subset, applied = held(widgets)
    panel = dashboard_panel([], widgets, "Communes", applied)
    assert panel["id"] == "m1" and panel["title"] == "Communes" and panel["auto"] is True
    assert [row["id"] for row in panel["rows"]] == ["m1.w1", "m1.w2", "m1.w3"]
    assert [row["kind"] for row in panel["rows"]] == ["range", "stat", "chart"]
    assert panel["rows"][0]["low"] == 100
    # The choice of the chart applied is the one of its row: the same key, the same condition (PR 3)
    assert panel["rows"][2]["applied_pick"] == widgets[2]["applied_pick"]
    assert panel["applied"] == applied
    assert panel["applied_settings"] == settings(panel)  # nothing left to apply
    assert model.parse(model.dumps([panel]))[0] == [panel]  # as the project keeps it


def test_the_next_pass_of_the_panel_takes_their_conditions_out_first_no_condition_twice():
    widgets = dashboard()
    subset, applied = held(widgets)
    panel = dashboard_panel([], widgets, "Communes", applied)
    text, own, left = pass_state.starting_point(subset, panel["applied"]["L"])
    assert (text, own, left) == (USER, (), False)
    written = recomposed(text, own, [part for step in steps(panel, qf, qv) for part in [step.condition]])
    for condition in layer_conditions(widgets, "L", qf, qv):
        assert written.count(condition) == 1
    # Unfilter of the panel gives back the filter of before the widgets
    assert pass_state.unfilter_subset(subset, panel["applied"]["L"]) == USER


def test_the_chart_choice_survives_the_reading_of_the_project():
    widgets = dashboard()
    _subset, applied = held(widgets)
    panel = dashboard_panel([], widgets, "Communes", applied)
    kept = pass_state.without_unapplied_picks(panel, qf, lambda _layer_id: qv)
    assert kept["rows"][2]["applied_pick"] == widgets[2]["applied_pick"]


def test_converted_twice_it_makes_nothing_more_even_once_its_choices_changed():
    widgets = dashboard()
    _subset, applied = held(widgets)
    panel = dashboard_panel([], widgets, "Communes", applied)
    used = model.with_module([], panel)
    used[0]["rows"][0]["low"] = 500
    used[0]["rows"][2].pop("applied_pick")
    assert converted_already(used, widgets)
    assert dashboard_panel(used, widgets, "Communes", applied) is None


def test_a_full_project_is_refused_unless_it_holds_the_panel_already():
    widgets = dashboard()
    full = [model.make_module([], f"P{number}") | {"id": f"m{number}"} for number in range(1, model.MAX_MODULES + 1)]
    with pytest.raises(model.ModuleError):
        dashboard_panel(full, widgets, "Communes", {})
    converted = model.with_module(full[:-1], dashboard_panel(full[:-1], widgets, "Communes", {}))
    assert len(converted) == model.MAX_MODULES and dashboard_panel(converted, widgets, "Communes", {}) is None


def test_the_panel_of_a_dashboard_takes_no_id_of_a_panel_gone():
    panel = dashboard_panel([model.make_module([], "A")], dashboard(), "Communes", {}, retired={"m2"})
    assert panel["id"] == "m3" and all(row["id"].startswith("m3.w") for row in panel["rows"])


def test_other_panels_keep_their_ids_and_the_new_one_comes_last():
    zones = model.make_module([], "Zones")
    panel = dashboard_panel([zones], dashboard(), "Dashboard", {})
    assert panel["id"] == "m2" and [row["id"] for row in panel["rows"]] == ["m2.w1", "m2.w2", "m2.w3"]
    assert not converted_already([zones], dashboard())


def test_a_panel_made_by_hand_with_the_same_widgets_is_not_taken_for_the_converted_one():
    """Not marked as made of them, applying by itself or not (one the agent made while the project could take no more
    panel, say): the dashboard still becomes a panel, its choices and conditions kept, held by someone."""
    widgets = dashboard()
    made = {key: value for key, value in dashboard_panel([], widgets, "Communes", {}).items() if key != "dashboard"}
    for auto in (True, False):
        by_hand = model.with_module([], dict(made, auto=auto))
        assert not converted_already(by_hand, widgets)
        panel = dashboard_panel(by_hand, widgets, "Communes", {})
        assert panel is not None and panel["id"] == "m2" and panel["auto"] is True


def test_the_converted_panel_is_known_by_its_mark_whatever_was_done_with_it():
    """Its option to apply by itself turned off, its rows edited: still the panel these widgets made (C4 of the review
    of 2026-12-13: a second panel was made); a copy of it is another panel."""
    widgets = dashboard()
    panel = dashboard_panel([], widgets, "Communes", {})
    assert panel["dashboard"] == stamp(widgets)
    used = model.changed_module(model.with_module([], panel), "m1", auto=False, title="Mine")
    used = model.with_row(used, "m1", dict(used[0]["rows"][0], low=900))
    used = model.without_row(used, "m1.w2")
    assert model.parse(model.dumps(used))[0] == used  # kept by the project
    assert converted_already(used, widgets) and dashboard_panel(used, widgets, "Communes", {}) is None
    copied = model.copy_module(used, "m1", "Copy")
    assert "dashboard" not in copied and not converted_already([copied], widgets)


def test_other_widgets_are_not_those_of_the_converted_panel():
    widgets = dashboard()
    converted = model.with_module([], dashboard_panel([], widgets, "Communes", {}))
    other = [dict(widgets[0], low=200)] + widgets[1:]  # the same widgets, another choice applied
    assert not converted_already(converted, other)
    assert dashboard_panel(converted, other, "Communes", {})["id"] == "m2"


def test_the_mark_is_of_the_widgets_as_the_project_kept_them():
    """The widgets as their layers left them (a bound let go) make the rows; the mark is of those read."""
    widgets = dashboard()
    rows = [dict(widgets[0], low=widgets[0]["minimum"])] + widgets[1:]
    panel = dashboard_panel([], rows, "Communes", {}, widgets)
    assert panel["rows"][0]["low"] == widgets[0]["minimum"] and panel["dashboard"] == stamp(widgets)
    assert converted_already([panel], widgets) and not converted_already([panel], rows)
