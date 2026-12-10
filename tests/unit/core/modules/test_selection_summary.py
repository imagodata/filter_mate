"""Selected features use the total chart's layout, including NULL, others and exact bin boundaries."""
import pytest

from core.agent.widgets import histogram_bars
from core.modules.selection_summary import selected_counts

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
