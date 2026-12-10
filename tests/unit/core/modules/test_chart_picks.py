"""A chart choice selects values/bins, with NULL-aware complements and choices crossed per host."""
import pytest

from core.modules.chart_picks import pick_expression, selection_expression

pytestmark = pytest.mark.unit


def qf(name):
    return '"' + name.replace('"', '""') + '"'


def qv(value):
    return "'" + str(value).replace("'", "''") + "'"


def test_categories_values_and_null():
    picked = {"values": ["école", None], "others": False, "named": ["école", "collège", None]}
    assert pick_expression("type", picked, qf, qv) == "(\"type\" IN ('école') OR \"type\" IS NULL)"


def test_awkward_values_are_quoted():
    picked = {"values": ["O'Brien", True, 3, 2.5], "others": False, "named": []}
    assert pick_expression("v", picked, qf, qv) == "\"v\" IN ('O''Brien', 'True', '3', '2.5')"


def test_others_without_null_bar_takes_null():
    picked = {"values": [], "others": True, "named": ["a", "b"]}
    assert pick_expression("f", picked, qf, qv) == "(NOT (\"f\" IN ('a', 'b')) OR \"f\" IS NULL)"


def test_others_with_null_bar_leaves_null():
    picked = {"values": [], "others": True, "named": ["a", None]}
    assert pick_expression("f", picked, qf, qv) == "(NOT (\"f\" IN ('a')) AND \"f\" IS NOT NULL)"


def test_others_and_a_named_value():
    picked = {"values": ["a"], "others": True, "named": ["a", "b"]}
    assert pick_expression("f", picked, qf, qv) == "(\"f\" IN ('a') OR (NOT (\"f\" IN ('a', 'b')) OR \"f\" IS NULL))"


def test_histogram_bin_and_last_bin():
    assert pick_expression("n", {"low": 0.1, "high": 0.30000000000000004, "last": False}, qf, qv) == \
        "\"n\" >= 0.1 AND \"n\" < 0.30000000000000004"
    assert pick_expression("n", {"low": 5.0, "high": 5.0, "last": True}, qf, qv) == "\"n\" >= 5.0 AND \"n\" <= 5.0"


def test_no_choice_is_empty():
    assert pick_expression("f", None, qf, qv) == ""
    assert pick_expression("f", {"values": [], "others": False, "named": ["a"]}, qf, qv) == ""


def test_two_charts_cross():
    charts = [("type", {"values": ["école"], "others": False, "named": ["école"]}),
              ("commune", {"values": ["Lyon"], "others": False, "named": ["Lyon"]}), ("pop", None)]
    assert selection_expression(charts, qf, qv) == "(\"type\" IN ('école')) AND (\"commune\" IN ('Lyon'))"
    assert selection_expression([("pop", None)], qf, qv) == ""


@pytest.mark.parametrize("named, expected", [([], "1 = 1"), ([None], '"f" IS NOT NULL')])
def test_an_others_bar_with_no_named_nonnull_values(named, expected):
    assert pick_expression("f", dict(values=[], others=True, named=named), qf, qv) == expected


def test_a_null_only_choice_and_quoted_field():
    assert pick_expression('a"b', dict(values=[None], others=False, named=[None]), qf, qv) == '"a""b" IS NULL'
