"""A tab compiles only enabled, known and nonempty row conditions."""
import pytest

from core.modules import kinds, model
from core.modules.apply_plan import plan, settings, status
# The plan still reads the cross role (task 5 replaces it); no stored row has it any more, so rows are built bare.
from core.modules.cross import fingerprint, make_cross

pytestmark = pytest.mark.unit


def test_plan_preserves_row_order_and_includes_previously_filtered_layers():
    tab = model.make_module([], "Zones")
    cross = make_cross(dict(id="m1.w1", kind="cross", layer_id="zones"), key="id",
                       targets=[dict(layer_id="cables")])
    cross["chosen"] = [7]
    number = kinds.get("range").make(dict(id="m1.w2", kind="range", layer_id="cables", field="n"),
                                      minimum=0, maximum=10)
    number["low"] = 4
    tab.update(rows=[cross, number, dict(number, id="m1.w3", on=False), {"id": "m1.w4", "kind": "future"}],
               applied={"old": dict(print="abc", conditions=[])})
    result = plan(tab, lambda s: '"' + s + '"', repr)
    assert result.cross == (cross,)
    # The source of the spatial list keeps its chosen features (08/12/2026).
    assert result.conditions == {"zones": ('"id" IN (7)',), "cables": ('"n" >= 4.0',)}
    assert result.layers == ("cables", "zones", "old")


def test_a_spatial_list_told_not_to_leaves_its_source_unfiltered():
    tab = model.make_module([], "Zones")
    cross = make_cross(dict(id="m1.w1", kind="cross", layer_id="zones"), key="id",
                       targets=[dict(layer_id="cables")], filter_source=False)
    cross["chosen"] = [7, "a"]
    assert plan(dict(tab, rows=[cross]), lambda s: '"' + s + '"', repr).conditions == {}
    assert plan(dict(tab, rows=[dict(cross, filter_source=True)]), lambda s: '"' + s + '"', repr).conditions == {
        "zones": ("\"id\" IN (7, 'a')",)}


def test_a_spatial_list_stored_before_the_option_filters_its_source():
    stored = dict(id="m1.w1", kind="cross", layer_id="zones", key="id", display="", targets=[dict(layer_id="c")],
                  predicates=["Intersect"], buffer=0.0, chosen=[1])
    assert kinds.get("cross").clean(stored, stored)["filter_source"] is True
    assert kinds.get("cross").clean(dict(stored, filter_source="no"), stored) is None


def test_empty_cross_and_wide_open_range_add_nothing():
    row = kinds.get("range").make(dict(id="m1.w1", kind="range", layer_id="L", field="n"), minimum=0, maximum=10)
    tab = dict(model.make_module([], "T"), rows=[row])
    assert plan(tab, repr, repr).layers == ()


def test_status_is_derived_from_actual_layer_filters():
    tab = model.make_module([], "T")
    assert status(tab, {}) == "none"
    tab["applied"] = {"L": dict(print=fingerprint("x"), conditions=[])}
    assert status(tab, {"L": "x"}) == "applied"
    assert status(tab, {"L": "y"}) == "changed"
    assert status(tab, {}) == "changed"


def test_criteria_stamp_ignores_titles_indicators_and_inactive_controls():
    number = kinds.get("range").make(dict(id="m1.w1", kind="range", layer_id="L", field="n"), minimum=0, maximum=10)
    tab = dict(model.make_module([], "T"), rows=[number])
    baseline = settings(tab)
    assert settings(dict(tab, rows=[])) == baseline
    changed = dict(number, low=4)
    tab["rows"] = [changed]
    stamp = settings(tab)
    assert stamp != baseline
    tab["rows"] = [dict(changed, title="Renamed", icon="zoom.png"),
                   dict(changed, id="m1.w2", on=False, low=6),
                   dict(id="m1.w3", kind="stat", layer_id="L", aggregate="count")]
    assert settings(tab) == stamp


def test_collapsing_a_group_and_switching_panel_style_change_no_effective_filter():
    row = make_cross(dict(id="m1.w1", kind="cross", layer_id="zones"), key="id",
                     targets=[dict(layer_id="cables")])
    row["chosen"] = [7]
    tab = dict(model.make_module([], "Zones"), rows=[row])
    baseline = settings(tab)
    changed = dict(tab, layout="groups", rows=[dict(row, collapsed=True)])
    assert settings(changed) == baseline and plan(changed, repr, repr).cross[0]["chosen"] == [7]


def test_showing_the_name_of_a_widget_is_display_only():
    row = kinds.get("range").make(dict(id="m1.w1", kind="range", layer_id="L", field="n"), minimum=0, maximum=10)
    row["low"] = 4
    tab = dict(model.make_module([], "T"), rows=[row])
    assert settings(tab) == settings(dict(tab, rows=[dict(row, show_title=True)]))
    kept = model.with_row([model.make_module([], "T")], "m1", dict(row, id="m1.w1", show_title=False))
    assert kept[0]["rows"][0]["show_title"] is False
    assert "show_title" not in model.with_row([model.make_module([], "T")], "m1", dict(row, id="m1.w1"))[0]["rows"][0]
