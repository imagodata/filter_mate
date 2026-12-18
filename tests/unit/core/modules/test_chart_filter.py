"""Filtrer of a panel takes the choice of a chart: its condition, its role, its rows, and a project read (PR 3)."""
import pytest

from core.modules import kinds, model, pass_state
from core.modules.apply_plan import FieldStep, plan, settings, steps
from core.modules.chart_picks import picked_bars, picked_count
from core.modules.widget_types import (
    PICK_FIELD, PICK_INVALID, PICK_SCOPE, condition_chart, condition_values, left_pick, pick_refusal, picked_rows,
)

pytestmark = pytest.mark.unit


def qf(name):
    return '"' + name.replace('"', '""') + '"'


def qv(value):
    return "'" + str(value).replace("'", "''") + "'" if isinstance(value, str) else repr(value)


def chart(row_id="m1.w1", field="type", numeric=False, data_expression="", **change):
    row = kinds.get("chart").make(dict(id=row_id, kind="chart", layer_id="L", layer_name="Zones", field=field),
                                  numeric=numeric, data_expression=data_expression)
    return dict(row, **change)


def values(row_id="m1.w2", field="type", chosen=("a",), **change):
    row = kinds.get("values").make(dict(id=row_id, kind="values", layer_id="L", field=field), values=["a", "b", "c"])
    return dict(row, chosen=list(chosen), **change)


def panel(*rows, **change):
    return dict(model.make_module([], "Zones"), rows=list(rows), **change)


def categories(values_=(), others=False, named=("a", "b")):
    return dict(values=list(values_), others=others, named=list(named))


def test_a_category_choice_is_the_list_of_its_values_as_the_dashboard_writes_it():
    assert condition_chart(chart(applied_pick=categories(["a", "b"])), qf, qv) == "\"type\" IN ('a', 'b')"


def test_the_others_bar_keeps_the_values_named_at_click_time_and_null():
    picked = chart(applied_pick=categories([], True, ["a", "b"]))
    assert condition_chart(picked, qf, qv) == "(NOT (\"type\" IN ('a', 'b')) OR \"type\" IS NULL)"
    with_null_bar = chart(applied_pick=categories([], True, ["a", None]))
    assert condition_chart(with_null_bar, qf, qv) == "(NOT (\"type\" IN ('a')) AND \"type\" IS NOT NULL)"


def test_null_alone_and_null_with_values():
    assert condition_chart(chart(applied_pick=categories([None], named=["a", None])), qf, qv) == '"type" IS NULL'
    assert condition_chart(chart(applied_pick=categories(["a", None], named=["a", None])), qf, qv) == \
        "(\"type\" IN ('a') OR \"type\" IS NULL)"


def test_a_class_keeps_its_low_bound_and_the_last_class_its_high_one():
    middle = chart(field="pop", numeric=True, applied_pick=dict(low=10.0, high=20.0, last=False))
    last = chart(field="pop", numeric=True, applied_pick=dict(low=90.0, high=100.0, last=True))
    assert condition_chart(middle, qf, qv) == '"pop" >= 10.0 AND "pop" < 20.0'
    assert condition_chart(last, qf, qv) == '"pop" >= 90.0 AND "pop" <= 100.0'


def test_a_chart_without_a_choice_filters_nothing_and_saved_panels_do_not_change():
    plain = chart()
    assert condition_chart(plain, qf, qv) == ""
    assert steps(panel(plain), qf, qv) == ()
    assert settings(panel(plain)) == settings(panel())
    assert settings(panel(chart(applied_pick=categories(["a"])))) != settings(panel())


def test_a_chart_with_a_choice_is_a_step_of_the_pass_in_its_order():
    picked = chart(applied_pick=categories(["a"]))
    assert steps(panel(values(chosen=["a", "b"]), picked), qf, qv) == (
        FieldStep("L", "\"type\" IN ('a', 'b')"), FieldStep("L", "\"type\" IN ('a')"))
    assert steps(panel(dict(picked, on=False)), qf, qv) == ()


def test_two_charts_of_one_layer_cross_their_choices_with_and():
    kind = chart(applied_pick=categories(["school"], named=["school", "college"]))
    town = chart("m1.w2", field="town", applied_pick=categories(["Lyon"], named=["Lyon", "Paris"]))
    assert plan(panel(kind, town), qf, qv).conditions == {
        "L": ("\"type\" IN ('school')", "\"town\" IN ('Lyon')")}


def test_a_chart_and_a_list_of_values_of_one_field_add_their_conditions():
    picked = chart(applied_pick=categories(["a", "b"], named=["a", "b", "c"]))
    listed = values(chosen=["b", "c"])
    assert kinds.get("chart").role == kinds.SHOWS_PICKS and kinds.SHOWS_PICKS in kinds.FILTERS
    assert plan(panel(listed, picked), qf, qv).conditions == {
        "L": (condition_values(listed, qf, qv), "\"type\" IN ('a', 'b')")}
    # The one row that filters a field is a field widget: a chart is not one, it moves next to a list of values.
    source, target = panel(picked, id="m1"), panel(listed, id="m2")
    target["rows"] = [dict(listed, id="m2.w1")]
    moved = model.moved_row([source, target], "m1.w1", "m2", 1)
    assert [row["kind"] for row in moved[1]["rows"]] == ["values", "chart"]


def test_the_choice_applied_is_kept_in_the_project_as_the_dashboard_freezes_it():
    stored = model.with_module([], panel(chart(applied_pick=dict(values=["a"], others=True, named=["a", "b"]))))
    assert stored[0]["rows"][0]["applied_pick"] == dict(values=["a"], named=["a", "b"], others=True)
    read, _version = model.parse(model.dumps(stored))
    assert read[0]["rows"][0]["applied_pick"] == dict(values=["a"], named=["a", "b"], others=True)
    histogram = model.with_module([], panel(chart(field="pop", numeric=True, applied_pick=dict(low=1, high=2))))
    assert histogram[0]["rows"][0]["applied_pick"] == dict(low=1.0, high=2.0, last=False)


def test_filtrer_takes_the_choices_the_charts_show_and_frees_the_others():
    rows = [chart(), chart("m1.w2", applied_pick=categories(["old"])), values("m1.w3"),
            chart("m1.w4", applied_pick=categories(["kept"]), on=False)]
    picks = {"m1.w1": dict(values=["a"], others=False, named=["a", "b"]), "m1.w4": categories(["new"])}
    taken = picked_rows(rows, picks, lambda row: "")
    assert taken[0]["applied_pick"] == dict(values=["a"], named=["a", "b"], others=False)
    assert "applied_pick" not in taken[1]  # its choice was cleared: Filtrer takes its condition back
    assert taken[2] == rows[2] and taken[3] == rows[3]  # a list, and a chart that is off, as they were
    assert "applied_pick" not in rows[0]  # the rows given are not changed


@pytest.mark.parametrize("row, refusal, picked, message", [
    (chart(scope="extent"), "", categories(["a"]), PICK_SCOPE),
    (chart(field="", data_expression='"a" * 2'), "", categories(["a"]), PICK_SCOPE),
    (chart(), PICK_FIELD, categories(["a"]), PICK_FIELD),  # its layer or its field gone
    (chart(), PICK_INVALID, categories(["a"]), PICK_INVALID),  # a virtual or joined field, a date and time
    (chart(), "", dict(values=[float("nan")], others=False, named=[]), PICK_INVALID),
    (chart(field="pop", numeric=True), "", dict(low=3.0, high=1.0, last=False), PICK_INVALID),
])
def test_a_choice_no_condition_can_say_stays_a_selection_and_holds_back_nothing(row, refusal, picked, message):
    applied = dict(row, applied_pick=categories(["old"])) if row.get("field") else row
    listed = values("m1.w2", chosen=["b"])
    taken = picked_rows([applied, listed], {row["id"]: picked, "m1.w2": None}, lambda _row: refusal)
    assert taken == [applied, listed]  # left as it was, what it applied too; the other rows are taken
    assert left_pick([applied, listed], {row["id"]: picked}, lambda _row: refusal) == message
    assert left_pick([applied, listed], {}, lambda _row: refusal) == ""  # without a choice: nothing to say
    assert left_pick([dict(applied, on=False)], {row["id"]: picked}, lambda _row: refusal) == ""


def test_why_a_choice_stays_a_selection_comes_before_its_field():
    asked = []
    assert pick_refusal(chart(scope="extent"), asked.append) == PICK_SCOPE and asked == []
    assert pick_refusal(dict(chart(), field=""), asked.append) == PICK_FIELD and asked == []
    assert pick_refusal(chart(), lambda row: "") == ""


def test_a_choice_taken_beside_one_left_out():
    rows = [chart(scope="extent"), chart("m1.w2", field="town")]
    picks = {"m1.w1": categories(["a"]), "m1.w2": categories(["Lyon"], named=["Lyon"])}
    taken = picked_rows(rows, picks, lambda row: "")
    assert "applied_pick" not in taken[0] and taken[1]["applied_pick"]["values"] == ["Lyon"]


def _applied(*conditions):
    return {"L": {"print": "0" * 16, "conditions": list(conditions)}}


def test_a_project_read_keeps_the_choices_its_applied_conditions_hold():
    kept = chart(applied_pick=categories(["a"]))
    histogram = chart("m1.w2", field="pop", numeric=True, applied_pick=dict(low=1.0, high=2.0, last=True))
    tab = panel(kept, histogram, applied=_applied("\"type\" IN ('a')", '"pop" >= 1.0', '"pop" <= 2.0'))
    assert pass_state.without_unapplied_picks(tab, qf, lambda _key: qv) == tab


def test_a_project_read_takes_out_a_choice_its_applied_conditions_do_not_hold():
    pending = chart(applied_pick=categories(["a"]))
    half = chart("m1.w2", field="pop", numeric=True, applied_pick=dict(low=1.0, high=2.0, last=True))
    tab = panel(pending, half, values("m1.w3"), applied=_applied('"pop" >= 1.0', "\"type\" IN ('b')"))
    read = pass_state.without_unapplied_picks(tab, qf, lambda _key: qv)
    assert ["applied_pick" in row for row in read["rows"]] == [False, False, False]
    assert read["rows"][2] == tab["rows"][2]
    nothing = panel(pending)  # no pass applied it (it failed, or an Unfilter took it back)
    assert "applied_pick" not in pass_state.without_unapplied_picks(nothing, qf, lambda _key: qv)["rows"][0]


def test_a_project_read_keeps_the_choice_of_a_layer_gone():
    tab = panel(chart(applied_pick=categories(["a"])))
    assert pass_state.without_unapplied_picks(tab, qf, lambda _key: qv, lambda _row: None) == tab


def test_the_bars_a_choice_holds_and_the_features_it_keeps():
    bars = [dict(value="a", count=5, others=False), dict(value=None, count=2, others=False),
            dict(value=None, count=3, others=True)]
    assert picked_bars(bars, categories([None])) == [1]
    assert picked_count(bars, categories(["a"], others=True)) == 8
    bins = [dict(low=0.0, high=1.0, count=4), dict(low=1.0, high=2.0, count=1), dict(low=2.0, high=3.0, count=6)]
    assert picked_bars(bins, dict(low=1.0, high=3.0, last=True)) == [1, 2]
    assert picked_count(bins, None) == 0


def test_derived_stages_place_the_condition_of_a_chart_before_a_spatial_filter():
    from core.modules.spatial import make_spatial
    picked = chart(applied_pick=categories(["a"]))
    spatial = make_spatial(dict(id="m1.w2", kind="spatial", layer_id="L", layer_name="Zones", title="", field=""),
                           key="id", targets=[dict(layer_id="T", layer_name="T")])
    tab = panel(picked, dict(spatial, chosen=[1]), applied={"L": {"print": "x", "conditions": [], "base": ""}})
    assert pass_state.derived_stages(tab, qf, qv, {"L"}) == {"m1.w2": "\"type\" IN ('a')"}


def test_a_step_hands_back_the_choice_each_chart_applied_only_with_the_same_condition():
    rows = [chart(applied_pick=categories(["a"])), chart("m1.w2", field="town"), values("m1.w3"),
            chart("m1.w4", applied_pick=categories(["kept"]))]
    step = [chart(applied_pick=categories(["b"])), chart("m1.w2", field="town", applied_pick=categories(["Lyon"])),
            dict(chart("m1.w4", field="other"), applied_pick=categories(["old"]))]
    taken = model.with_applied_picks(panel(*rows), step)["rows"]
    assert taken[0]["applied_pick"]["values"] == ["b"] and taken[1]["applied_pick"]["values"] == ["Lyon"]
    assert taken[2] == rows[2]  # not a chart
    assert taken[3]["applied_pick"]["values"] == ["kept"]  # its field changed since: what it holds stays
    renamed = dict(rows[0], title="Kinds", shape="pie", label_expression='"type"')
    assert "applied_pick" not in model.with_applied_picks(panel(renamed), [chart()])["rows"][0]
    assert model.with_applied_picks(panel(*rows), []) == panel(*rows)


def test_a_copy_of_a_panel_applies_none_of_the_choices_of_its_charts():
    source = model.with_module([], panel(chart(applied_pick=categories(["a"])), applied=_applied("x")))
    copied = model.copy_module(source, "m1", "Copy")
    assert "applied_pick" not in copied["rows"][0] and copied["applied"] == {}
    assert source[0]["rows"][0]["applied_pick"]["values"] == ["a"]


def test_the_model_is_told_a_chart_filters_only_when_it_does():
    assert "filters" not in kinds.get("chart").summary(chart(), True)
    assert kinds.get("chart").summary(chart(applied_pick=categories(["a"])), False)["filters"] is True


def test_most_classes_of_a_cloud_kept_leave_out_those_left_out():
    """The classes listed are those QGIS saw in a sample: keeping most of them must not leave out the rare ones it
    missed. A few kept are those few."""
    def quoted_field(name):
        return f'"{name}"'

    classes = dict(field="Classification", values=[1, 2, 5, 6, 7], chosen=[1, 2, 5, 6], coding="las")
    assert condition_values(classes, quoted_field, str) == '"Classification" NOT IN (7)'
    assert condition_values(dict(classes, chosen=[2, 6]), quoted_field, str) == '"Classification" IN (2, 6)'
    # A value written twice by the agent or a file counts once; as many values that are not those offered filter.
    assert condition_values(dict(classes, chosen=[2, 2, 6]), quoted_field, str) == '"Classification" IN (2, 2, 6)'
    assert condition_values(dict(classes, values=[1, 2], chosen=[1, 1]), quoted_field, str) == '"Classification" IN (1, 1)'
    assert condition_values(dict(classes, values=[1, 2, 2], chosen=[2, 1]), quoted_field, str) == ""
    assert condition_values(dict(classes, chosen=[1, 2, 5, 6, 7]), quoted_field, str) == ""
    plain = {key: value for key, value in classes.items() if key != "coding"}
    assert condition_values(plain, quoted_field, str) == '"Classification" IN (1, 2, 5, 6)'
