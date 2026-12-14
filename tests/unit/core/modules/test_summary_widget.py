# -*- coding: utf-8 -*-
"""The summary widget of a custom panel: several statistics of one field, as the Statistical Summary panel of QGIS.

Its description holds what it shows (a field or an expression, the statistics in order, the scope), never a value it
read: the model sees it whole, values shared or not.
"""
import json

import pytest

from core.agent import widgets
from core.modules import kinds, model
from core.modules import widget_types as types
from core.modules.errors import WidgetError

pytestmark = pytest.mark.unit


def base(**fields):
    return dict({"id": "m1.w1", "kind": "summary", "layer_id": "L", "layer_name": "Layer", "title": "", "field": "n"},
                **fields)


def test_the_summary_shows_its_layer_in_custom_panels_only():
    descriptor = kinds.get(types.SUMMARY)
    assert descriptor.role == kinds.SHOWS and descriptor.condition is None and not descriptor.dashboard
    assert types.SUMMARY not in widgets.KINDS and types.SUMMARY not in kinds.names(dashboard=True)
    assert types.SUMMARY in kinds.names()
    with pytest.raises(WidgetError):  # the dashboard of 5.1 never held one
        widgets.make([], types.SUMMARY, "L", "Layer", field="n")


def test_the_statistics_of_each_type_are_those_of_the_qgis_panel():
    assert types.SUMMARY_STATISTICS[types.NUMBER] == (
        "count", "sum", "mean", "median", "stdev", "stdev_sample", "min", "max", "range", "minority", "majority",
        "variety", "q1", "q3", "iqr", "missing")
    assert set(types.SUMMARY_STATISTICS[types.DATE]) < set(types.STATISTICS)
    for value_type, defaults in types.SUMMARY_DEFAULTS.items():
        assert set(defaults) <= set(types.SUMMARY_STATISTICS[value_type])
    assert len(types.STATISTICS) == len(set(types.STATISTICS))


def test_make_keeps_the_order_asked_once_and_refuses_another_type():
    made = kinds.get("summary").make(base(), statistics=["median", "count", "median"], value_type=types.NUMBER)
    assert made["statistics"] == ["median", "count"] and made["field"] == "n"
    with pytest.raises(WidgetError, match="text field: median"):
        kinds.get("summary").make(base(), statistics=["count", "median"], value_type=types.TEXT)
    with pytest.raises(WidgetError, match="Not statistics of a widget: average"):
        kinds.get("summary").make(base(), statistics=["average"])
    with pytest.raises(WidgetError, match="list"):
        kinds.get("summary").make(base(), statistics="median")
    with pytest.raises(WidgetError, match="field or expression"):
        kinds.get("summary").make(base(field=""))
    assert kinds.get("summary").make(base())["statistics"] == []  # the defaults of its type, once read


def test_an_expression_replaces_the_field_as_for_a_stat():
    made = kinds.get("summary").make(base(field=""), data_expression=' "a" * 2 ', scope="extent")
    assert (made["field"], made["data_expression"], made["scope"]) == ("", '"a" * 2', "extent")


def test_a_stored_summary_is_read_tolerantly():
    text = json.dumps({"version": model.VERSION, "modules": [{"id": "m1", "title": "Stats", "rows": [
        base(statistics=["median", "from_the_future", "q1", 3], scope="layer", extra=True),
        base(id="m1.w2", statistics="median"),
        base(id="m1.w3", field="", statistics=["count"]),
    ]}]})
    modules, _version = model.parse(text)
    rows = modules[0]["rows"]
    assert [row["id"] for row in rows] == ["m1.w1", "m1.w2"]  # the third, without field nor expression, is refused
    assert rows[0]["statistics"] == ["median", "q1"] and rows[0]["scope"] == "layer" and "extra" not in rows[0]
    assert rows[1]["statistics"] == [] and "scope" not in rows[1]


def test_a_version_without_the_summary_keeps_its_row_as_it_is(monkeypatch):
    monkeypatch.setattr(kinds, "_KINDS", {name: kind for name, kind in kinds._KINDS.items() if name != "summary"})
    stored = base(statistics=["median"], anything={"kept": [1, 2]})
    text = json.dumps({"version": model.VERSION, "modules": [{"id": "m1", "title": "Stats", "rows": [stored]}]})
    modules, _version = model.parse(text)
    assert modules[0]["rows"] == [stored]
    assert json.loads(model.dumps(modules))["modules"][0]["rows"] == [stored]


def test_the_model_sees_what_it_shows_never_a_value():
    row = kinds.get("summary").make(base(), statistics=["mean", "q3"], scope="layer")
    for shared in (True, False):
        assert kinds.get("summary").summary(row, shared) == {"statistics": ["mean", "q3"], "scope": "layer"}
    plain = kinds.get("summary").make(base(field=""), data_expression="$area")
    assert kinds.get("summary").summary(plain, False) == {"statistics": "default", "scope": "selection",
                                                         "data_expression": "$area"}


@pytest.mark.parametrize("named, value_type, shown", [
    ([], types.NUMBER, ("count", "sum", "mean", "median", "stdev", "min", "max")),
    ([], types.TEXT, ("count", "distinct", "missing", "majority")),
    ([], types.DATE, ("count", "min", "max", "range")),
    (["q3", "median", "min_length"], types.NUMBER, ("q3", "median")),
    (["median", "q1"], types.TEXT, ("count", "distinct", "missing", "majority")),  # none of its type: the defaults
    (["max", "min"], types.DATE, ("max", "min")),
    (["median"], "", ("median",)),  # not read yet: what it names
    ([], "", ("count",)),
])
def test_the_keys_shown_follow_the_type_of_the_values(named, value_type, shown):
    assert types.summary_keys(base(statistics=named), value_type) == shown


def test_a_summary_filters_nothing_and_writes_no_criterion():
    from core.modules.apply_plan import settings
    row = kinds.get("summary").make(base(), statistics=["mean"])
    module = model.with_row([model.make_module([], "Stats")], "m1", row)[0]
    other = model.with_row([model.make_module([], "Stats")], "m1", dict(row, statistics=["median"]))[0]
    assert settings(module) == settings(other) == settings(dict(module, rows=[]))
