"""Selected features use the total chart's layout, including NULL, others and exact bin boundaries."""
import bisect
import random
from decimal import Decimal

import pytest

from core.agent.widgets import histogram_bars, range_edges
from core.modules.facet_rows import aggregate
from core.modules.selection_summary import selected_counts
from core.modules.widget_types import _number, _numbers

pytestmark = pytest.mark.unit


def test_categories_keep_the_total_order_and_others_membership():
    bars = [dict(value="a", count=8), dict(value="b", count=3), dict(value=None, count=2),
            dict(value=None, count=5, others=True)]
    assert selected_counts(bars, "categories", ["unknown", None, "b"]) == [0, 1, 1, 1]
    assert [bar["count"] for bar in bars] == [8, 3, 2, 5]
    assert selected_counts(bars, "categories", []) == [0, 0, 0, 0]


def test_others_includes_null_when_null_is_not_named():
    bars = [dict(value="a", count=4), dict(others=True, count=5)]
    assert selected_counts(bars, "categories", [None, "other", "a"]) == [1, 2]


@pytest.mark.parametrize("values", [
    [-10, -9.9, -9], [0, 5e-324], [-1.7e308, 0, 1.7e308], [1e15, 1e15 + 1, 1e15 + 2], [5, 5],
])
def test_selected_histogram_matches_exact_total_intervals(values):
    bars = histogram_bars(values)
    assert selected_counts(bars, "histogram", values) == [bar["count"] for bar in bars]
    assert sum(selected_counts(bars, "histogram", values)) == len(values)


def test_histogram_ignores_outside_and_non_numeric_values():
    bars = [dict(low=0.0, high=1.0, count=5), dict(low=1.0, high=2.0, count=5)]
    values = [-1, 0, 1, 2, 3, None, "1", True, float("nan"), float("inf")]
    assert selected_counts(bars, "histogram", values) == [1, 2]
    assert selected_counts([], "histogram", values) == []


def test_category_values_use_the_same_plain_representation_as_the_total():
    bars = [dict(value="(1, 2)", count=2), dict(value=True, count=1), dict(value="O'Brien", count=3)]
    assert selected_counts(bars, "categories", [(1, 2), True, "O'Brien"]) == [1, 1, 1]


PLAIN = [None, 0, 1, -1, 7, 7.0, 2.5, -2.5, 1e15, 1e15 + 1, 5e-324, 1.7e308, -1.7e308]
ODD = [True, False, float("nan"), float("inf"), float("-inf"), 10 ** 400, Decimal("3.5"), "4", "x", "", "nan", b"5"]


def _one_by_one(bars, values):
    """How the bars were counted before 2026-12-28: a value at a time, 0.1 s for the 300,000 of a long layer."""
    counts, lows = [0] * len(bars), [bar["low"] for bar in bars]
    for number in filter(lambda number: number is not None, map(_number, values)):
        index = bisect.bisect_right(lows, number) - 1
        if index >= 0 and (number < bars[index]["high"] or index == len(bars) - 1 and number <= bars[index]["high"]):
            counts[index] += 1
    return counts


@pytest.mark.parametrize("seed", range(60))
def test_many_values_give_the_figures_they_gave_one_by_one(seed):
    draw = random.Random(seed)
    some = draw.choice([PLAIN, PLAIN + ODD, [None], [3, 3.0, None], [draw.uniform(-5, 5) for _ in range(20)]])
    whole, chosen = ([draw.choice(some) for _ in range(draw.randint(0, 40))] for _ in range(2))
    numbers = [number for number in map(_number, whole) if number is not None]
    assert _numbers(whole) == numbers and _numbers(iter(whole)) == numbers
    assert all(type(number) is float for number in _numbers(whole))
    expected = sum(numbers) if numbers else None
    assert aggregate("sum", whole, len(whole)) == expected
    bars = histogram_bars(whole)
    if numbers and min(numbers) < max(numbers):
        edges = range_edges(min(numbers), max(numbers), len(bars))
        laid_out = [dict(low=low, high=high) for low, high in zip(edges, edges[1:])]
        assert bars == [dict(bar, count=count) for bar, count in zip(laid_out, _one_by_one(laid_out, whole))]
    assert selected_counts(bars, "histogram", chosen) == _one_by_one(bars, chosen)
