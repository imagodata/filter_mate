# -*- coding: utf-8 -*-
"""Widgets the agent makes: their description, and the filter they write."""
import json
import math

import pytest

from core.agent.widgets import (
    CATEGORIES, CHART, HISTOGRAM, MAX_BARS, MAX_VALUES, MAX_WIDGETS, NOTHING, RANGE, RANGE_BINS, STAT, VALUES,
    WidgetError, category_bars, condition, conjuncts, decimals, dumps, histogram_bars, joined, kept_span,
    layer_conditions, make, parse, range_counts, range_edges, range_histogram, range_reading_holds, read_range,
    rebased, recomposed, reflected, replaced, rest_of_filter, summary, unknown_bins, wide_open, widget_conditions, without,
)

pytestmark = pytest.mark.unit


def qf(name):
    return '"' + name.replace('"', '""') + '"'


def qv(value):
    if value is None:
        return "NULL"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return repr(value)
    return "'" + str(value).replace("'", "''") + "'"


def a_range(widgets=(), **changes):
    values = dict(kind=RANGE, layer_id="L1", layer_name="communes", field="pop", minimum=0, maximum=1000)
    values.update(changes)
    return make(list(widgets), **values)


def some_values(widgets=(), **changes):
    values = dict(kind=VALUES, layer_id="L1", layer_name="communes", field="dep", values=["31", "09", "11"])
    values.update(changes)
    return make(list(widgets), **values)


class TestMake:
    def test_range(self):
        widget = a_range(title="  Population ")
        assert widget["id"] == "w1" and widget["title"] == "Population"
        assert (widget["minimum"], widget["maximum"], widget["low"], widget["high"]) == (0, 1000, 0, 1000)

    def test_values_sorted_and_all_ticked(self):
        widget = some_values()
        assert widget["values"] == ["09", "11", "31"] and widget["chosen"] == ["09", "11", "31"]

    def test_values_with_null_and_numbers(self):
        widget = some_values(values=[3, None, 1])
        assert widget["values"] == [1, 3, None]

    def test_stat(self):
        assert make([], STAT, "L1", "communes")["aggregate"] == "count"
        assert make([], STAT, "L1", "communes", field="pop", aggregate="sum")["aggregate"] == "sum"

    @pytest.mark.parametrize("changes, words", [
        (dict(kind="pie"), "kind"),
        (dict(minimum=None), "numeric"),
        (dict(minimum=5, maximum=5), "same value"),
        (dict(minimum=float("nan")), "numeric"),
    ])
    def test_range_refused(self, changes, words):
        with pytest.raises(WidgetError, match=words):
            a_range(**changes)

    def test_a_number_beyond_a_float_is_refused_not_raised(self):
        with pytest.raises(WidgetError, match="numeric"):
            a_range(maximum=10 ** 400)
        assert parse(json.dumps([dict(a_range(), maximum=10 ** 400)])) == []

    @pytest.mark.parametrize("minimum, maximum, integer, places", [
        (3, 17, True, 0),
        (0.125, 10.006, False, 2),  # as before for a span of a few units
        (0.0, 1000.0, False, 2),  # never fewer than 2 for decimal numbers of an ordinary size
        (0.001, 0.005, False, 5),  # a hundredth of the span still shows: not rounded to 0
        (1234.5678, 1234.5679, False, 6),
        (1e6, 1e6 + 1e-4, False, 4),  # not 6: a step of 1e-6 at 1e6 is no change for Qt 5 (1e-12 of the size)
        (5e10, 5e10 + 1e9, False, 0),
        (-1.7e308, 1.7e308, False, 0),  # a span beyond the largest float
        (0.0, 1e-300, False, 15),  # at most as many as a float holds
    ])
    def test_decimals_follow_the_span_and_the_size(self, minimum, maximum, integer, places):
        assert decimals({"minimum": minimum, "maximum": maximum, "integer": integer}) == places

    @pytest.mark.parametrize("minimum, maximum", [(0.3, 0.1 + 0.2), (0.0, 1e-17), (1e6, 1e6 + 1e-6)])
    def test_a_range_whose_ends_round_to_one_number_is_refused(self, minimum, maximum):
        with pytest.raises(WidgetError, match="too little"):
            a_range(minimum=minimum, maximum=maximum)

    @pytest.mark.parametrize("stored, minimum, maximum, low, high", [
        (dict(low=0.13), 0.125, 0.9, 0.125, 0.9),  # 0.125 shown 0.13: ties away from 0, as Qt
        (dict(high=9.99), 0.0, 9.994, 0.0, 9.994),
        (dict(low=-0.13), -0.125, 3.0, -0.125, 3.0),
        (dict(low=0.5, high=0.75), 0.125, 0.9, 0.5, 0.75),  # chosen by the user: kept
    ])
    def test_a_bound_saved_rounded_at_an_end_by_5_1_is_read_as_that_end(self, stored, minimum, maximum, low, high):
        widget = parse(dumps([dict(a_range(minimum=minimum, maximum=maximum), **stored)]))[0]
        assert (widget["low"], widget["high"]) == (low, high)
        assert condition(widget, qf, qv) == ("" if (low, high) == (minimum, maximum) else
                                             '"pop" >= 0.5 AND "pop" <= 0.75')

    def test_too_many_values(self):
        with pytest.raises(WidgetError, match="range widget"):
            some_values(values=[str(n) for n in range(MAX_VALUES + 1)])
        with pytest.raises(WidgetError, match="no values"):
            some_values(values=[])

    def test_stat_needs_a_field_but_for_count(self):
        with pytest.raises(WidgetError, match="numeric field"):
            make([], STAT, "L1", "communes", "", aggregate="mean")
        with pytest.raises(WidgetError, match="aggregate"):
            make([], STAT, "L1", "communes", field="pop", aggregate="median")

    def test_at_most_so_many(self):
        widgets = []
        for number in range(MAX_WIDGETS):
            widgets.append(make(widgets, STAT, "L1", "communes"))
        with pytest.raises(WidgetError, match="remove one"):
            make(widgets, STAT, "L1", "communes")

    def test_one_filtering_widget_per_field_of_a_layer(self):
        first = a_range()
        with pytest.raises(WidgetError, match="already"):
            some_values([first], field="pop")
        assert some_values([first])["id"] == "w2"
        assert make([first], STAT, "L1", "communes", field="pop", aggregate="sum")  # a number filters nothing


class TestCondition:
    def test_a_range_left_wide_open_filters_nothing(self):
        assert condition(a_range(), qf, qv) == ""

    def test_range_bounds(self):
        widget = dict(a_range(), low=100.0, high=500.0)
        assert condition(widget, qf, qv) == '"pop" >= 100.0 AND "pop" <= 500.0'
        assert condition(dict(widget, integer=True), qf, qv) == '"pop" >= 100 AND "pop" <= 500'
        assert condition(dict(a_range(), high=10.0), qf, qv) == '"pop" <= 10.0'

    def test_values(self):
        widget = some_values()
        assert condition(widget, qf, qv) == ""
        assert condition(dict(widget, chosen=["31"]), qf, qv) == '"dep" IN (\'31\')'
        assert condition(dict(widget, chosen=[]), qf, qv) == NOTHING

    def test_quotes_are_quoted(self):
        widget = some_values(field='na"me', values=["l'Isle", "x"])
        assert condition(dict(widget, chosen=["l'Isle"]), qf, qv) == '"na""me" IN (\'l\'\'Isle\')'

    def test_null_is_a_value(self):
        widget = some_values(values=["a", None, "b"])
        assert condition(dict(widget, chosen=[None]), qf, qv) == '"dep" IS NULL'
        assert condition(dict(widget, chosen=["a", None]), qf, qv) == '("dep" IN (\'a\') OR "dep" IS NULL)'


class TestLayerConditions:
    def test_what_the_widgets_of_a_layer_write_widget_by_widget(self):
        first = dict(a_range(), low=100.0)
        second = some_values([first], field="type", values=["a", "b"])
        second = dict(second, chosen=["a"])
        other = make([first, second], RANGE, "L2", "routes", field="len", minimum=0, maximum=9)
        widgets = [first, second, other]
        assert layer_conditions(widgets, "L1", qf, qv) == ['"pop" >= 100.0', '"type" IN (\'a\')']
        assert layer_conditions(widgets, "L2", qf, qv) == []
        assert layer_conditions(widgets, "L9", qf, qv) == []

    def test_a_range_writes_a_condition_for_each_bound(self):
        widget = dict(a_range(), low=100.0, high=500.0)
        assert widget_conditions(widget, qf, qv) == ['"pop" >= 100.0', '"pop" <= 500.0']

    def test_stat_widgets_never_filter(self):
        assert layer_conditions([make([], STAT, "L1", "communes")], "L1", qf, qv) == []


class TestConjuncts:
    @pytest.mark.parametrize("expression, expected", [
        ("", []),
        ('"a" = 1', ['"a" = 1']),
        ('("a" >= 1) AND ("b" = \'x AND y\')', ['"a" >= 1', '"b" = \'x AND y\'']),
        ("((a) AND (b OR c)) AND d", ["a", "b OR c", "d"]),
        ("(a) OR (b)", ["(a) OR (b)"]),
        ("((a))", ["a"]),
        ("x BETWEEN 1 AND 5 AND y", ["x BETWEEN 1 AND 5", "y"]),
        ("CASE WHEN a AND b THEN 1 END = 1 AND z", ["CASE WHEN a AND b THEN 1 END = 1", "z"]),
        ("'it''s' = n and k", ["'it''s' = n", "k"]),
        ('"x AND y" = 1', ['"x AND y" = 1']),
        ("is_android = 1 AND b", ["is_android = 1", "b"]),
        ('"t" = 1 AND "c" = 1 OR "x" = 2', ['"t" = 1 AND "c" = 1 OR "x" = 2']),  # OR binds less than AND
        ('("a" = 1 AND "b" = 2 OR "c" = 3)', ['"a" = 1 AND "b" = 2 OR "c" = 3']),
        ("(a OR b) AND c", ["a OR b", "c"]),
        ('"t" = 1 -- towns', ['"t" = 1 -- towns']),  # a comment: one condition, never cut
        ('"a" = 1 /* x AND y */ AND "c" = 2', ['"a" = 1 /* x AND y */ AND "c" = 2']),
        ("`a and b` = 1 AND c", ["`a and b` = 1", "c"]),
        ("a AND (b", ["a AND (b"]),  # not well formed: one condition
        ("a AND", ["a AND"]),
    ])
    def test_the_conditions_joined_by_and_at_the_top(self, expression, expected):
        assert conjuncts(expression) == expected

    def test_joined(self):
        assert joined([]) == "" and joined(["a OR b"]) == "a OR b"
        assert joined(["a", "b OR c"]) == "(a) AND (b OR c)"
        assert conjuncts(joined(["a", "b OR c", "d BETWEEN 1 AND 2"])) == ["a", "b OR c", "d BETWEEN 1 AND 2"]


class TestRecomposed:
    LOW = '"h" >= 16.5'

    def test_a_bound_moved_keeps_the_filter_of_the_agent(self):
        current = '("h" >= 16.5) AND ("usage" = \'R\')'
        assert recomposed(current, [self.LOW], ['"h" >= 19.5']) == '("h" >= 19.5) AND ("usage" = \'R\')'

    def test_a_widget_alone_in_the_filter(self):
        assert recomposed(self.LOW, [self.LOW], ['"h" >= 19.5']) == '"h" >= 19.5'

    def test_widening_a_bound_takes_its_condition_out_and_nothing_else(self):
        current = '("usage" = \'R\') AND ("h" >= 16.5)'
        assert recomposed(current, [self.LOW], []) == '"usage" = \'R\''
        assert recomposed(self.LOW, [self.LOW], []) == ""

    def test_a_first_condition_joins_what_is_there(self):
        assert recomposed("", [], [self.LOW]) == self.LOW
        assert recomposed('"u" = 1', [], [self.LOW]) == '("u" = 1) AND ("h" >= 16.5)'

    def test_nothing_to_change_is_the_filter_itself(self):
        current = '"u" = 1 AND "h" >= 16.5'
        assert recomposed(current, [self.LOW], [self.LOW]) is current
        assert recomposed(current, [], []) is current
        assert recomposed('(("u" = 1)) AND ("h" >= 16.5)', [], ['"h" >= 16.5'], unique=True) \
            == '(("u" = 1)) AND ("h" >= 16.5)'

    def test_a_condition_the_filter_lost_is_not_looked_for(self):
        assert recomposed('"u" = 1', [self.LOW], ['"h" >= 19.5']) == '("u" = 1) AND ("h" >= 19.5)'

    def test_the_new_conditions_take_the_place_of_the_first_old_one(self):
        current = '("a" = 1) AND ("h" >= 16.5) AND ("h" <= 20) AND ("z" = 2)'
        assert recomposed(current, [self.LOW, '"h" <= 20'], ['"h" >= 18']) == '("a" = 1) AND ("h" >= 18) AND ("z" = 2)'

    def test_a_condition_already_there_is_written_again_so_that_taking_the_widget_away_leaves_it(self):
        user = '"dep" IN (\'31\')'
        ticked = recomposed(user, [], [user])
        assert ticked == f"({user}) AND ({user})"
        assert recomposed(ticked, [user], []) == user

    def test_unique_for_a_filter_restored_with_the_widgets(self):
        assert recomposed('"h" >= 19.5', [], ['"h" >= 19.5'], unique=True) == '"h" >= 19.5'


    def test_a_condition_with_a_line_comment_keeps_its_bracket_after_the_comment(self):
        assert recomposed('"t" = 1 -- towns', [], ['"pop" >= 100.0']) == '("t" = 1 -- towns\n) AND ("pop" >= 100.0)'

    def test_a_filter_of_the_user_with_an_or_keeps_its_meaning(self):
        user = '"t" = 1 AND "c" = 1 OR "x" = 2'
        assert recomposed(user, [], ['"pop" >= 100.0']) == f'({user}) AND ("pop" >= 100.0)'
        assert recomposed(f'({user}) AND ("pop" >= 100.0)', ['"pop" >= 100.0'], []) == user


class TestRebased:
    def _two(self):
        first = a_range()
        return [first, some_values([first], field="type", values=["a", "b"])]

    def test_what_the_turn_made_goes_whatever_the_user_did_with_it(self):
        made = self._two()
        moved = [dict(made[0], low=300.0), made[1]]
        assert rebased(moved, made, []) == []
        assert rebased(moved, made, [made[1]]) == [made[1]]

    def test_a_widget_moved_since_the_turn_is_the_users(self):
        before, after = self._two(), [dict(self._two()[0], low=100.0), self._two()[1]]
        mine = [dict(after[0], low=300.0), after[1]]
        assert rebased(mine, after, before) == mine  # the turn moved w1, the user moved it again: theirs
        assert rebased(after, after, before) == before

    def test_the_other_widgets_stay_as_they_are(self):
        made = self._two()
        other = dict(a_range(field="len", layer_id="L2"), id="w9", low=5.0)
        assert rebased([*made, other], made, []) == [other]

    def test_a_widget_the_turn_removed_comes_back_and_goes_again(self):
        before = self._two()
        assert rebased([before[1]], [before[1]], before) == [before[1], before[0]]
        assert rebased(before, before, [before[1]]) == [before[1]]

    def test_a_layer_to_leave_alone_is_left_alone(self):
        made = self._two()
        assert rebased(made, made, [], skip=lambda widget: widget["layer_id"] == "L1") == made


class TestRestOfFilter:
    def test_what_else_filters_the_layer_in_a_fixed_order(self):
        assert rest_of_filter('("z" = 2) AND ("h" >= 16.5) AND ("a" = 1)', ['"h" >= 16.5']) == ('"a" = 1', '"z" = 2')
        assert rest_of_filter("", []) == ()
        assert rest_of_filter('"h" >= 16.5', ['"h" >= 16.5']) == ()


class TestReflected:
    def _widgets(self):
        low = dict(a_range(), low=100.0, high=500.0)
        values = dict(some_values([low], field="type", values=["a", "b"]), chosen=["a"])
        return [low, values, a_range(field="len", layer_id="L2")]

    def test_what_the_filter_holds_stays(self):
        widgets = self._widgets()
        held = '("dep" = 1) AND ("pop" >= 100.0) AND ("pop" <= 500.0) AND ("type" IN (\'a\'))'
        assert reflected(widgets, "L1", held, qf, qv) == widgets

    def test_a_filter_cleared_lets_every_widget_of_the_layer_go(self):
        widgets = self._widgets()
        now = reflected(widgets, "L1", "", qf, qv)
        assert (now[0]["low"], now[0]["high"]) == (0, 1000) and now[1]["chosen"] == ["a", "b"]
        assert now[2] == widgets[2]  # another layer

    def test_a_bound_alone_goes_when_its_condition_is_the_one_gone(self):
        widgets = self._widgets()
        now = reflected(widgets, "L1", '("pop" >= 100.0) AND ("type" IN (\'a\'))', qf, qv)
        assert (now[0]["low"], now[0]["high"]) == (100.0, 1000) and now[1]["chosen"] == ["a"]

    def test_a_filter_of_the_agent_alone_lets_the_widgets_go(self):
        now = reflected(self._widgets(), "L1", '"dep" = \'31\'', qf, qv)
        assert (now[0]["low"], now[0]["high"]) == (0, 1000) and now[1]["chosen"] == ["a", "b"]

    def test_no_one_tickable_all_unticked_is_held_as_1_equals_0(self):
        values = dict(some_values(), chosen=[])
        assert reflected([values], "L1", NOTHING, qf, qv) == [values]
        assert reflected([values], "L1", "", qf, qv)[0]["chosen"] == ["09", "11", "31"]


class TestStore:
    def test_round_trip(self):
        widgets = [a_range(), ]
        widgets.append(some_values(widgets))
        widgets.append(make(widgets, STAT, "L1", "communes", "", field="pop", aggregate="mean"))
        assert parse(dumps(widgets)) == widgets

    @pytest.mark.parametrize("stored", ["", "nope", "{}", "[1, 2]", json.dumps([{"kind": "range"}])])
    def test_what_cannot_be_read_is_left_out(self, stored):
        assert parse(stored) == []

    def test_damaged_state_is_put_back_in_bounds(self):
        widget = dict(a_range(), low=-5, high=99999)
        assert parse(dumps([widget]))[0]["low"] == 0 and parse(dumps([widget]))[0]["high"] == 1000
        values = dict(some_values(), chosen=["31", "nope"])
        assert parse(dumps([values]))[0]["chosen"] == ["31"]

    def test_duplicate_ids_kept_once(self):
        widget = a_range()
        assert len(parse(dumps([widget, widget]))) == 1

    def test_summary_without_the_values(self):
        widgets = [a_range(title="Pop")]
        widgets.append(some_values(widgets))
        rows = summary(widgets)
        assert rows[0] == {"widget_id": "w1", "kind": "range", "layer": "communes", "title": "Pop", "field": "pop",
                           "low": 0, "high": 1000}
        assert rows[1]["values"] == 3 and rows[1]["ticked"] == 3 and "09" not in json.dumps(rows)

    def test_summary_unshared_hides_the_range_selection(self):
        widgets = [a_range(title="Pop")]
        widgets.append(some_values(widgets))
        rows = summary(widgets, share_values=False)
        assert "low" not in rows[0] and "high" not in rows[0]
        assert rows[0]["kind"] == "range" and rows[0]["widget_id"] == "w1"  # still listed, removable
        assert "1000" not in json.dumps(rows)

    def test_without_and_replaced(self):
        widgets = [a_range()]
        widgets.append(some_values(widgets))
        assert [widget["id"] for widget in without(widgets, "w1")] == ["w2"]
        with pytest.raises(WidgetError, match="w1, w2"):
            without(widgets, "w9")
        moved = replaced(widgets, dict(widgets[0], low=10.0))
        assert moved[0]["low"] == 10.0 and moved[1] == widgets[1]
        assert replaced(widgets, {"id": "w1"}) == widgets  # a broken state changes nothing


class TestChart:
    def test_a_numeric_field_makes_a_histogram_a_text_field_categories(self):
        assert make([], CHART, "L1", "communes", field="pop", numeric=True)["mode"] == HISTOGRAM
        assert make([], CHART, "L1", "communes", field="dep")["mode"] == CATEGORIES

    def test_a_chart_needs_a_field(self):
        with pytest.raises(WidgetError, match="needs a field"):
            make([], CHART, "L1", "communes")

    def test_a_chart_filters_nothing_and_takes_no_field_from_a_filtering_widget(self):
        first = a_range()
        chart = make([first], CHART, "L1", "communes", field="pop", numeric=True)
        assert layer_conditions([first, chart], "L1", qf, qv) == []
        assert condition(chart, qf, qv) == ""
        assert some_values([chart], field="pop", values=[1, 2])["kind"] == VALUES  # a chart is no filter on pop

    def test_round_trip_and_summary(self):
        chart = make([], CHART, "L1", "communes", field="dep", title="Par département")
        assert parse(dumps([chart])) == [chart]
        assert summary([chart])[0]["mode"] == CATEGORIES
        assert parse(dumps([dict(chart, mode="pie")])) == []

    def test_category_bars_most_frequent_then_the_others(self):
        counts = [(f"v{index}", index) for index in range(1, 12)]  # 66 features in 11 values
        bars = category_bars(counts, total=66)
        assert [bar["value"] for bar in bars[:3]] == ["v11", "v10", "v9"] and len(bars) == MAX_BARS + 1
        assert bars[-1] == {"value": None, "count": 6, "others": True}  # v1 + v2 + v3
        assert category_bars([("a", 2), (None, 1)], total=3)[1] == {"value": None, "count": 1, "others": False}

    def test_histogram_bars(self):
        bars = histogram_bars([0, 1, 2, 9, 10, None, "x"], bins=5)
        assert [bar["count"] for bar in bars] == [2, 1, 0, 0, 2]
        assert bars[0]["low"] == 0 and bars[-1]["high"] == 10
        assert histogram_bars([3, 3]) == [{"low": 3.0, "high": 3.0, "count": 2}]
        assert histogram_bars([None]) == []

    @pytest.mark.parametrize("values", [
        [-10, -9.9, -9], [0, 5e-324], [-1.7e308, 0, 1.7e308], [1e15, 1e15 + 1, 1e15 + 2],
    ])
    def test_histogram_counts_match_the_intervals_a_click_selects(self, values):
        bars = histogram_bars(values)
        expected = [sum(bar["low"] <= value and (value < bar["high"] or
                        index == len(bars) - 1 and value <= bar["high"]) for value in values)
                    for index, bar in enumerate(bars)]
        assert [bar["count"] for bar in bars] == expected
        assert sum(expected) == len(values)

    @pytest.mark.parametrize("values, low, high, counts", [
        ([-1.7e308, 1.7e308], -1.7e308, 1.7e308, [1] + [0] * 8 + [1]),  # span beyond the largest float
        ([0, 5e-324], 0, 5e-324, [0] * 5 + [1] + [0] * 3 + [1]),  # coincident edges: empty half-open bins
        ([10 ** 400, 1, 2, float("inf"), float("nan")], 1, 2, [1] + [0] * 8 + [1]),  # not finite: left out
    ])
    def test_histogram_of_extreme_numbers(self, values, low, high, counts):
        bars = histogram_bars(values)
        assert [bar["count"] for bar in bars] == counts
        assert bars[0]["low"] == low and bars[-1]["high"] == high
        assert all(math.isfinite(bar[key]) for bar in bars for key in ("low", "high"))


class TestRangeHistogram:
    """The bars under the handles of a range: counted on the bounds of the widget, not on the values read."""

    def test_on_the_bounds_given_each_edge_in_the_bar_above_it_and_the_maximum_in_the_last(self):
        assert range_histogram([0, 2.5, 5, 7.5, 10], 0, 10, bins=4) == [1, 1, 1, 2]
        assert range_histogram([0, 9.99], 0, 10, bins=4) == [1, 0, 0, 1]
        assert len(range_histogram([], 0, 10)) == RANGE_BINS and sum(range_histogram([], 0, 10)) == 0

    def test_the_bounds_are_those_given_not_those_of_the_values(self):
        assert range_histogram([4, 5], 0, 10, bins=5) == [0, 0, 2, 0, 0]

    def test_a_value_outside_the_bounds_or_not_a_finite_number_is_left_out(self):
        values = [-0.001, 10.001, None, "5", True, float("nan"), float("inf"), -float("inf"), 10 ** 400, 5]
        assert range_histogram(values, 0, 10, bins=2) == [0, 1]

    @pytest.mark.parametrize("low, high", [(-1.7e308, 1.7e308), (0, 5e-324), (1e15, 1e15 + 2)])
    def test_edges_of_extreme_bounds_never_decrease_and_end_on_the_bounds(self, low, high):
        edges = range_edges(low, high)
        assert edges[0] == low and edges[-1] == high and edges == sorted(edges)
        assert all(math.isfinite(edge) for edge in edges)
        assert sum(range_histogram([low, high], low, high)) == 2


class TestRangeReadingHolds:
    """The numbers read wide open, shown again while the range is narrower, as long as the layer read now agrees."""

    OPENED = read_range([0.5, 0.8, 1.2, 3.0, 5.5, 6.0, 7.0, 7.4, 8.0, 10.0], 0, 10).values  # bars [3, 1, 4, 2] in 4

    def narrowed(self, low, high, **changes):
        return dict(a_range(minimum=0, maximum=10, **changes), low=low, high=high)

    def now(self, values):
        return read_range(values, 0, 10).values

    def test_the_numbers_read_now_are_what_the_condition_keeps_of_those_read_wide_open(self):
        assert range_counts(self.OPENED, 0, 10, bins=4) == [3, 1, 4, 2]
        widget = self.narrowed(1.0, 10.0)
        assert range_reading_holds(self.OPENED, self.now([1.2, 3.0, 5.5, 6.0, 7.0, 7.4, 8.0, 10.0]), widget)

    @pytest.mark.parametrize("now", [
        [3.0, 5.5, 6.0, 7.0, 7.4, 8.0, 10.0],  # the feature of 1.2 deleted: a bar cut by the bound
        [1.2, 1.3, 3.0, 5.5, 6.0, 7.0, 7.4, 8.0, 10.0],  # one added there
        [1.9, 3.0, 5.5, 6.0, 7.0, 7.4, 8.0, 10.0],  # one moved to the next of the 24 bars
        [1.2, 3.0, 5.5, 6.0, 7.0, 7.4, 8.0],  # the one at the maximum gone
    ])
    def test_any_change_of_a_feature_shown_is_seen_in_a_bar_cut_or_whole(self, now):
        assert not range_reading_holds(self.OPENED, self.now(now), self.narrowed(1.0, 10.0))

    def test_the_bounds_as_the_condition_writes_them(self):
        values = read_range([2, 3, 4, 5, 6], 0, 10).values
        assert kept_span(values, self.narrowed(3.0, 5.0)) == (1, 4)  # >= 3 and <= 5: both kept
        assert kept_span(values, self.narrowed(0.0, 10.0)) == (0, 5)  # at the ends: no condition
        assert kept_span(values, self.narrowed(2.6, 5.4, integer=True)) == (1, 4)  # written 3 and 5
        assert kept_span(values, self.narrowed(5.5, 5.5)) == (4, 4)

    def test_what_is_left_out_of_the_bars_is_counted(self):
        reading = read_range([None, -1, 11, float("nan"), "x", 4, 2], 0, 10)
        assert list(reading.values) == [2.0, 4.0] and (reading.outside, reading.empty) == (4, 1)

    def test_the_bars_a_layer_filtered_by_its_range_cannot_tell(self):
        assert unknown_bins(self.narrowed(2.5, 7.0), bins=4) == [True, False, True, True]
        assert unknown_bins(self.narrowed(0.0, 10.0), bins=4) == [False] * 4
        assert unknown_bins(self.narrowed(0.0, 7.5), bins=4) == [False, False, False, True]

    def test_wide_open(self):
        widget = self.narrowed(3.0, 4.0)
        assert wide_open(widget) == dict(widget, low=0, high=10) and condition(wide_open(widget), qf, qv) == ""
