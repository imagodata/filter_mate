# -*- coding: utf-8 -*-
"""What a widget asks, told on values: the same answer as the condition it writes (core/modules/facet_rows.py)."""
import sqlite3

import pytest

from core.modules import facet_rows, kinds
from core.modules.widget_types import condition_chart

pytestmark = pytest.mark.unit

VALUES = [None, "cafe", "bar", "o'fil", 1, 2, 2.5, 3, 7.25, 10]


def quoted(value):
    return "'" + value.replace("'", "''") + "'" if isinstance(value, str) else repr(value)


def kept_by_the_database(condition):
    if not condition:
        return list(range(len(VALUES)))
    with sqlite3.connect(":memory:") as base:
        base.execute("CREATE TABLE t (id INTEGER, f)")
        base.executemany("INSERT INTO t VALUES (?, ?)", enumerate(VALUES))
        return [row[0] for row in base.execute(f"SELECT id FROM t WHERE {condition} ORDER BY id")]


def told(row, picked=None):
    test = facet_rows.test_of(row, picked)
    return [index for index, value in enumerate(VALUES) if test is None or test(value)]


@pytest.mark.parametrize("row", [
    dict(kind="values", field="f", values=["cafe", "bar", "o'fil"], chosen=["cafe", "o'fil"]),
    dict(kind="values", field="f", values=["cafe", "bar", None], chosen=["cafe", None]),
    dict(kind="values", field="f", values=["cafe", "bar"], chosen=["cafe", "bar"]),
    dict(kind="values", field="f", values=["cafe", "bar"], chosen=[]),
    dict(kind="map_choice", field="f", chosen=[1, 3, "bar"]),
])
def test_a_list_says_what_its_condition_says(row):
    condition = kinds.get(row["kind"]).condition(row, lambda name: f'"{name}"', quoted)
    assert told(row) == kept_by_the_database(condition)


@pytest.mark.parametrize("low, high, integer", [(1, 10, False), (2, 10, False), (1, 7.25, False), (2.5, 3, False),
                                                (1.6, 9.4, True)])
def test_a_range_says_what_its_condition_says(low, high, integer):
    row = dict(kind="range", field="f", minimum=1, maximum=10, low=low, high=high, integer=integer)
    condition = kinds.get("range").condition(row, lambda name: f'"{name}"', quoted)
    # SQLite sorts a text after every number: a field of numbers holds none
    texts = {index for index, value in enumerate(VALUES) if isinstance(value, str)}
    assert [i for i in told(row) if i not in texts] == [i for i in kept_by_the_database(condition) if i not in texts]


@pytest.mark.parametrize("picked", [
    {"values": ["cafe"]}, {"values": ["cafe", None]}, {"values": [], "others": True, "named": ["cafe", "bar"]},
    {"values": ["bar"], "others": True, "named": ["cafe", "bar", None]}, {"low": 2, "high": 3},
    {"low": 2, "high": 3, "last": True},
])
def test_a_bar_says_what_its_condition_says(picked):
    row = dict(kind="chart", field="f", mode="categories", applied_pick=picked)
    texts = {index for index, value in enumerate(VALUES) if isinstance(value, str)} if "low" in picked else set()
    kept = kept_by_the_database(condition_chart(row, lambda name: f'"{name}"', quoted))
    assert [i for i in told(row, picked) if i not in texts] == [i for i in kept if i not in texts]


def test_a_widget_turned_off_or_without_a_choice_asks_nothing():
    row = dict(kind="values", field="f", values=["a", "b"], chosen=["a"])
    assert facet_rows.test_of(row) is not None and facet_rows.test_of(dict(row, on=False)) is None
    assert facet_rows.test_of(dict(kind="chart", field="f"), None) is None
    assert facet_rows.test_of(dict(kind="stat", field="f")) is None


def test_what_is_counted_for_the_duo():
    assert facet_rows.counted(dict(kind="chart")) and facet_rows.counted(dict(kind="stat", scope="selection"))
    for row in (dict(kind="summary"), dict(kind="chart", scope="extent"), dict(kind="stat", scope="layer"),
                dict(kind="values", coding="las")):
        assert not facet_rows.counted(row)
    assert not facet_rows.told(dict(kind="chart", scope="extent"), {"values": [1]})
    assert facet_rows.told(dict(kind="chart", scope="extent"))


def test_the_column_of_a_widget():
    assert facet_rows.column_of(dict(kind="stat", aggregate="count")) is None
    assert facet_rows.column_of(dict(kind="chart", field="f")) == (False, "f")
    assert facet_rows.column_of(dict(kind="chart", data_expression="f + 1")) == (True, "f + 1")
    assert facet_rows.label_of(dict(kind="chart", field="f", label_expression="g")) == (True, "g")


def test_the_figures():
    assert facet_rows.aggregate("count", (), 4) == 4
    assert facet_rows.aggregate("mean", [1, None, 2], 3) == 1.5 and facet_rows.aggregate("sum", [1, 2.5], 2) == 3.5
    assert facet_rows.aggregate("min", [3, 1], 2) == 1 and facet_rows.aggregate("max", [3, 1], 2) == 3
    assert facet_rows.aggregate("mean", [None], 1) is None
    assert facet_rows.value_counts(["a", "b", "a", None], ["a", "c", None]) == [2, 0, 1]


def test_a_figure_beside_that_of_the_whole_layer():
    mean = dict(kind="stat", field="f", aggregate="mean")
    assert facet_rows.figure(mean, [3, 4], [1, 3, 4, 8], (2, 4)) == facet_rows.Figure(3.5, 4, low=1, high=8)
    assert facet_rows.figure(mean, [], [1, 3], (0, 2)).value is None
    count = dict(kind="stat", aggregate="count")
    assert facet_rows.figure(count, (), (), (2, 4)) == facet_rows.Figure(2, 4, low=0, high=4)


def test_the_share_of_some_values():
    share = dict(kind="stat", field="status", aggregate="share", among=["todo", "again"])
    found = facet_rows.figure(share, ["todo", "done"], ["todo", "done", "again", None], (2, 4))
    assert found == facet_rows.Figure(1, 2, 0.5, 0.5, 0, 1)
    assert facet_rows.figure(share, [], ["todo"], (0, 1))[:4] == (0, 1, None, 1)  # no visit: no share of them
    assert facet_rows.column_of(share) == (False, "status")


def test_how_many_for_each_feature_of_another_layer():
    per = dict(kind="stat", aggregate="per", per=dict(layer_id="P", layer_name="places"))
    found = facet_rows.figure(per, (), (), (86, 12000), (20, 3000))
    assert found == facet_rows.Figure(4.3, 4, low=0, high=8)
    assert facet_rows.figure(per, (), (), (0, 12000), (0, 3000)).value is None
    assert facet_rows.column_of(per) is None
