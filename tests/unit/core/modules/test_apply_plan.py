"""A tab compiles only enabled, known and nonempty row conditions."""
import pytest

from core.modules import kinds, model
from core.modules.apply_plan import FieldStep, SpatialStep, plan, settings, steps
from core.modules.spatial import make_spatial

pytestmark = pytest.mark.unit


def _spatial(row_id="m1.w1", **change):
    row = make_spatial(dict(id=row_id, kind="spatial", layer_id="zones", layer_name="Zones", title="Z", field=""),
                       key="id", targets=[dict(layer_id="cables", layer_name="Cables")])
    return dict(row, **change)


def _range(row_id="m1.w2", **change):
    row = kinds.get("range").make(dict(id=row_id, kind="range", layer_id="cables", field="n"), minimum=0, maximum=10)
    return dict(row, low=4, **change)


def test_plan_preserves_row_order_and_includes_previously_filtered_layers():
    tab = model.make_module([], "Zones")
    spatial = _spatial(chosen=[7])
    number = _range()
    tab.update(rows=[spatial, number, dict(number, id="m1.w3", on=False), {"id": "m1.w4", "kind": "future"}],
               applied={"old": dict(print="abc", conditions=[])})
    result = plan(tab, lambda s: '"' + s + '"', repr)
    assert result.spatial == (spatial,) and result.cross == ()
    assert result.conditions == {"cables": ('"n" >= 4.0',)}
    assert result.layers == ("cables", "zones", "old")


def test_a_spatial_filter_told_not_to_leaves_its_source_out_of_the_layers():
    tab = dict(model.make_module([], "Zones"), rows=[_spatial(chosen=[7], filter_source=False)])
    assert plan(tab, repr, repr).layers == ("cables",)
    assert plan(dict(tab, rows=[_spatial(chosen=[7])]), repr, repr).layers == ("cables", "zones")


def test_empty_cross_and_wide_open_range_add_nothing():
    row = kinds.get("range").make(dict(id="m1.w1", kind="range", layer_id="L", field="n"), minimum=0, maximum=10)
    tab = dict(model.make_module([], "T"), rows=[row])
    assert plan(tab, repr, repr).layers == ()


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
    row = _spatial(chosen=[7])
    tab = dict(model.make_module([], "Zones"), rows=[row])
    baseline = settings(tab)
    changed = dict(tab, layout="groups", rows=[dict(row, collapsed=True)])
    assert settings(changed) == baseline and plan(changed, repr, repr).spatial[0]["chosen"] == [7]


def test_showing_the_name_of_a_widget_is_display_only():
    row = kinds.get("range").make(dict(id="m1.w1", kind="range", layer_id="L", field="n"), minimum=0, maximum=10)
    row["low"] = 4
    tab = dict(model.make_module([], "T"), rows=[row])
    assert settings(tab) == settings(dict(tab, rows=[dict(row, show_title=True)]))
    kept = model.with_row([model.make_module([], "T")], "m1", dict(row, id="m1.w1", show_title=False))
    assert kept[0]["rows"][0]["show_title"] is False
    assert "show_title" not in model.with_row([model.make_module([], "T")], "m1", dict(row, id="m1.w1"))[0]["rows"][0]


def _tab(*rows):
    return dict(model.make_module([], "Zones"), rows=list(rows))


def test_each_field_step_uses_the_quote_function_of_its_layer():
    from filtermate_core.filter.pk_formatter import qgis_string_literal, sql_string_literal
    rows = []
    for index, layer_id in enumerate(("sql", "expression"), 1):
        row = kinds.get("values").make(dict(id=f"m1.w{index}", kind="values", layer_id=layer_id, field="name"),
                                       values=[r"a\b", "other"])
        row["chosen"] = [r"a\b"]
        rows.append(row)
    found = steps(_tab(*rows), '"{}"'.format, repr,
                  quote_value_for_layer=lambda key: sql_string_literal if key == "sql" else qgis_string_literal)
    assert found == (FieldStep("sql", '"name" IN (' + sql_string_literal(r"a\b") + ')'),
                     FieldStep("expression", '"name" IN (' + qgis_string_literal(r"a\b") + ')'))


def test_steps_follow_the_order_of_the_widgets():
    number, spatial = _range(), _spatial(chosen=[7])
    values = kinds.get("values").make(dict(id="m1.w3", kind="values", layer_id="poles", field="t"), values=["a", "b"])
    values["chosen"] = ["a"]
    found = steps(_tab(number, spatial, values), '"{}"'.format, repr)
    assert [type(step) for step in found] == [FieldStep, SpatialStep, FieldStep]
    assert found[0] == FieldStep("cables", '"n" >= 4.0') and found[1].row == spatial
    assert found[2].layer_id == "poles" and found[2].condition


def test_an_empty_choice_is_no_step():
    def count(**change):
        return len(steps(_tab(_spatial(**change)), repr, repr))

    assert count(mode="multiple_selection", chosen=[]) == 0
    assert count(mode="single_selection", chosen=[]) == 0
    assert count(mode="multiple_selection", chosen=[1]) == 1
    assert count(mode="multiple_selection", chosen=[1], key="") == 0
    assert count(mode="single_selection", chosen=[1], key="") == 0
    assert count(mode="custom_selection", expression='"name"') == 0
    assert count(mode="custom_selection", expression="") == 0
    assert count(mode="custom_selection", expression="  ") == 0
    assert count(mode="custom_selection", expression="COALESCE(\"a\", 'b')") == 0
    assert count(mode="custom_selection", expression='"name" = \'a\'') == 1
    assert count(mode="custom_selection", expression='"name" = \'a\'', key="") == 1


def test_a_spatial_filter_with_no_layer_to_filter_is_no_step():
    """20/12/2026: none ticked in its row, it filters nothing, its source neither."""
    waiting = _tab(_spatial(chosen=[1], targets=[]))
    assert steps(waiting, repr, repr) == () and plan(waiting, repr, repr).spatial == ()
    assert plan(waiting, repr, repr).layers == () and settings(waiting) == settings(_tab())
    from core.modules.apply_plan import last_spatial
    assert last_spatial(dict(_tab(), rows=[_spatial(chosen=[1]), _spatial("m1.w3", chosen=[2], targets=[])]))["id"] == "m1.w1"


def test_settings_and_steps_agree_on_an_empty_choice():
    empty = _tab(_spatial(mode="custom_selection", expression='"name"'), _spatial(mode="multiple_selection"),
                 _spatial(chosen=[1], key=""))
    assert plan(empty, repr, repr).spatial == () and settings(empty) == settings(_tab())
    kept = _tab(_spatial(mode="custom_selection", expression='"name" = 1'))
    assert len(plan(kept, repr, repr).spatial) == 1 and settings(kept) != settings(_tab())


def test_an_inactive_widget_is_no_step():
    number = _range()
    off = _tab(dict(number, on=False), _spatial(chosen=[1], on=False))
    assert steps(off, repr, repr) == ()
    assert len(steps(_tab(number), repr, repr)) == 1


def test_a_stat_or_an_unknown_row_is_no_step():
    stat = dict(id="m1.w3", kind="stat", layer_id="L", aggregate="count")
    assert steps(_tab(stat, {"id": "m1.w4", "kind": "future"}), repr, repr) == ()


def test_a_wide_open_range_is_no_step():
    row = kinds.get("range").make(dict(id="m1.w1", kind="range", layer_id="L", field="n"), minimum=0, maximum=10)
    assert steps(_tab(row), repr, repr) == ()


def test_steps_run_in_the_order_the_panel_shows_not_the_order_of_storage():
    a, b, c = _range("m1.w1"), _spatial("m1.w2", chosen=[1]), _range("m1.w3")
    tab = _tab(a, b, c)

    def ids(found):
        return [step.layer_id if isinstance(step, FieldStep) else step.row["id"] for step in found]

    assert ids(steps(tab, repr, repr)) == ["cables", "m1.w2", "cables"]
    shown = steps(tab, repr, repr, order=["m1.w2", "m1.w1", "m1.w3"])
    assert isinstance(shown[0], SpatialStep) and isinstance(shown[1], FieldStep)
    # A row the order does not name follows, in storage order; an unknown id in the order is ignored.
    rest = steps(tab, repr, repr, order=["m1.w3", "ghost"])
    assert [type(step) for step in rest] == [FieldStep, FieldStep, SpatialStep]
    assert steps(tab, repr, repr, order=None) == steps(tab, repr, repr)
    repeated = steps(tab, repr, repr, order=["m1.w3", "m1.w3", "m1.w2"])
    assert [type(step) for step in repeated] == [FieldStep, SpatialStep, FieldStep]
    assert repeated[0] == steps(tab, repr, repr)[2] and repeated[1].row["id"] == "m1.w2"


def test_the_last_spatial_filter_is_the_one_whose_step_runs_last():
    from core.modules.apply_plan import last_spatial
    first, second = _spatial("m1.w1", chosen=[7]), _spatial("m1.w3", chosen=[8])
    tab = dict(model.make_module([], "Zones"), rows=[first, _range(), second])
    assert last_spatial(tab) == second
    assert last_spatial(tab, order=["m1.w3", "m1.w2", "m1.w1"]) == first  # the order the panel shows
    assert last_spatial(dict(tab, rows=[first, dict(second, chosen=[])])) == first  # no choice: no step
    assert last_spatial(dict(tab, rows=[_range()])) is None


def _around(**change):
    """The lower panel of the duo « around » (``ready_duos._around``): every amenity it shows, the layers within 150 m."""
    row = make_spatial(dict(id="m2.w1", kind="spatial", layer_id="amenities", layer_name="Amenities", title="W",
                            field=""), mode="custom_selection", expression='"fid" IS NOT NULL',
                       targets=[dict(layer_id="tourism"), dict(layer_id="roads")], filter_source=False,
                       settings=dict(buffer_value=150.0))
    return dict(row, **change)


def test_a_spatial_filter_from_what_the_other_panel_keeps_follows_its_pass():
    """2026-12-18: the amenities chosen above, the layers around them below. Run first, it read every amenity."""
    from core.modules.apply_plan import follows, pass_order
    chart = kinds.get("chart").make(dict(id="m1.w1", kind="chart", layer_id="amenities", field="amenity"))
    above, below = [chart], [_around()]
    assert follows(below, above) and not follows(above, below)
    assert pass_order(["m2", "m1"], {"m1": above, "m2": below}) == ["m1", "m2"]
    assert not follows([_around(on=False)], above) and not follows(below, [dict(chart, layer_id="other")])
    assert not follows([_around(expression="fid")], above)  # a field chooses nothing: no step of the pass
    assert not follows(below, [dict(id="m1.w2", kind="stat", layer_id="amenities", aggregate="count")])  # counts
    # It filters one of its targets too: the spatial filter takes them over and goes first, as before
    shared = [chart, kinds.get("range").make(dict(id="m1.w3", kind="range", layer_id="roads", field="n"),
                                             minimum=0, maximum=10)]
    assert not follows(below, shared)
    assert pass_order(["m1", "m2"], {"m1": shared, "m2": below}) == ["m2", "m1"]
    # Neither reads what the other keeps: the spatial filter that chooses first, the others in their order
    assert pass_order(["m1", "m3", "m2"], {"m1": [chart], "m2": [_spatial(chosen=[7])], "m3": []}) == ["m2", "m1", "m3"]


def test_a_spatial_filter_that_filters_its_source_too_still_goes_first():
    """filter_source true, the default of the editor and of create_widget: run last, its step would write over the
    condition of the chart on the amenities (with « — »), and the panel above would say « Changes to apply »."""
    from core.modules.apply_plan import follows, pass_order
    chart = kinds.get("chart").make(dict(id="m1.w1", kind="chart", layer_id="amenities", field="amenity"))
    below = [_around(filter_source=True)]
    assert not follows(below, [chart])
    assert pass_order(["m1", "m2"], {"m1": [chart], "m2": below}) == ["m2", "m1"]
    chosen = make_spatial(dict(id="m2.w1", kind="spatial", layer_id="amenities", layer_name="Amenities", title="S",
                               field=""), mode="multiple_selection", key="fid", targets=[dict(layer_id="roads")])
    chosen = dict(chosen, chosen=[7])  # filter_source left as make_spatial makes it: true
    assert not follows([chosen], [chart]) and pass_order(["m1", "m2"], {"m1": [chart], "m2": [chosen]}) == ["m2", "m1"]


def test_a_spatial_filter_replaces_the_layers_of_a_panel_it_targets_with_dash_only():
    """A gesture that asks both passes (a widget given to another panel): the one whose « — » replaces a layer the
    other filters takes its conditions off there, which then passes again (follow-up of #162)."""
    from core.modules.apply_plan import replaces_on
    chart = kinds.get("chart").make(dict(id="m1.w1", kind="chart", layer_id="amenities", field="amenity"))
    roads = kinds.get("range").make(dict(id="m1.w3", kind="range", layer_id="roads", field="n"), minimum=0, maximum=10)
    below = [_around()]  # « — » by default on both sides, targets tourism and roads, its source left alone
    assert replaces_on(below, [roads]) and not replaces_on(below, [chart])  # amenities: its source, not filtered
    assert replaces_on([_around(filter_source=True)], [chart])  # its source filtered with « — » too
    assert not replaces_on([_around(settings=dict(other_layers_combine_operator="AND"))], [roads])  # it adds to it
    assert not replaces_on([_around(on=False)], [roads]) and not replaces_on([_around(expression="fid")], [roads])
    assert not replaces_on([roads], [roads]) and not replaces_on(below, [])
