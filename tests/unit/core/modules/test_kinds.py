# -*- coding: utf-8 -*-
"""Widget kinds share their construction, stored state and expressions with every host."""
from dataclasses import replace
import json
from pathlib import Path
import subprocess
import sys

import pytest

from core.agent import widgets
from core.modules import kinds

pytestmark = pytest.mark.unit


def test_the_four_dashboard_kinds_keep_their_roles_and_icons():
    assert kinds.names(dashboard=True) == widgets.KINDS == ("range", "values", "stat", "chart")
    assert [kinds.get(name).role for name in widgets.KINDS] == [kinds.FIELD, kinds.FIELD, kinds.SHOWS,
                                                                    kinds.SHOWS_PICKS]
    assert kinds.get("range").icon == kinds.get("values").icon == "filter.png"
    assert kinds.get("stat").icon == kinds.get("chart").icon == "identify_alt.png"
    assert kinds.get("values").condition is not None and kinds.get("stat").condition is None
    assert kinds.get("chart").condition is not None  # a chart filters with the choice Filtrer applied
    assert widgets.WidgetError is kinds.WidgetError


def test_duplicate_names_are_rejected_and_unknown_names_are_absent():
    with pytest.raises(ValueError):
        kinds.register(kinds.get("range"))
    assert kinds.get("from_the_future") is None


def test_a_tab_only_kind_cannot_enter_the_legacy_dashboard(monkeypatch):
    monkeypatch.setattr(kinds, "_KINDS", dict(kinds._KINDS))
    previous = kinds.names(dashboard=False)
    kinds.register(replace(kinds.get("stat"), name="module_stat", dashboard=False))
    assert kinds.names(dashboard=False) == previous + ("module_stat",)
    assert "module_stat" not in kinds.names(dashboard=True)
    with pytest.raises(widgets.WidgetError):
        widgets.make([], "module_stat", "L", "Layer")
    assert widgets.parse(json.dumps([{"id": "w1", "kind": "module_stat", "layer_id": "L"}])) == []


@pytest.mark.parametrize("name, args", [
    ("range", {"field": "height", "minimum": 0.125, "maximum": 10.006}),
    ("values", {"field": "status", "values": [None, "open", "closed"]}),
    ("stat", {"field": "height", "aggregate": "mean"}),
    ("chart", {"field": "height", "numeric": True}),
])
def test_kind_construction_and_cleaning_match_the_dashboard(name, args):
    entry = {"id": "m1.w1", "kind": name, "layer_id": "L", "layer_name": "Layer", "title": "Title", "field": args["field"]}
    original = dict(entry)
    descriptor = kinds.get(name)
    made = descriptor.make(entry, **args)
    clean = descriptor.clean(made, entry)
    dashboard = widgets.make([], name, "L", "Layer", "Title", **args)
    assert clean == dict(dashboard, id="m1.w1")
    assert entry == original  # a factory does not mutate a row the project already holds


@pytest.mark.parametrize("shape, numeric, mode", [
    ("", True, "histogram"), ("columns", True, "categories"), ("pie", False, "categories"),
    ("bars", True, "categories"), ("histogram", True, "histogram"),
])
def test_chart_formats_and_extent_survive_storage(shape, numeric, mode):
    row = widgets.make([], "chart", "L", "Layer", field="x", numeric=numeric, shape=shape, scope="extent")
    saved, = widgets.parse(widgets.dumps([row]))
    assert saved == row and saved["mode"] == mode and saved["scope"] == "extent"
    assert widgets.summary([saved])[0]["shape"] == (shape or "histogram")


def test_histogram_requires_a_numeric_field():
    with pytest.raises(widgets.WidgetError, match="numeric field"):
        widgets.make([], "chart", "L", "Layer", field="label", shape="histogram")


def test_the_facade_uses_registered_callbacks(monkeypatch):
    monkeypatch.setattr(kinds, "_KINDS", dict(kinds._KINDS))
    kind = kinds.get("stat")
    called = []

    def make(entry, **args):
        called.append("make")
        return kind.make(entry, **args)

    def clean(stored, base):
        called.append("clean")
        return kind.clean(stored, base)

    monkeypatch.setitem(kinds._KINDS, "stat", replace(kind, make=make, clean=clean,
                        summary=lambda row, shared: {"from_registry": True},
                        condition=lambda row, qf, qv: "registered condition"))
    row = widgets.make([], "stat", "L", "Layer")
    assert called == ["make", "clean"]
    assert widgets.summary([row])[0]["from_registry"] is True
    assert widgets.condition(row, repr, repr) == "registered condition"


@pytest.mark.parametrize("name, field, args", [
    ("range", "n", {"minimum": 10, "maximum": 0}),
    ("range", "", {"minimum": 0, "maximum": 10}),
    ("values", "", {"values": ["open"]}),
])
def test_direct_kind_construction_also_refuses_a_row_that_cannot_be_read(name, field, args):
    entry = {"id": "m1.w1", "kind": name, "layer_id": "L", "layer_name": "Layer", "title": "", "field": field}
    with pytest.raises(kinds.WidgetError):
        kinds.get(name).make(entry, **args)


def test_a_range_summary_keeps_its_values_private_when_not_shared():
    row = widgets.make([], "range", "L", "Layer", field="n", minimum=0, maximum=100)
    assert kinds.get("range").summary(row, False) == {}
    assert kinds.get("range").summary(row, True) == {"low": 0.0, "high": 100.0}


def test_only_a_setting_is_stored_off():
    from core.modules import model
    tab = model.make_module([], "Zones")
    for name, args in (("stat", {}), ("range", {"field": "n", "minimum": 0, "maximum": 10})):
        base = dict(id=model.new_row_id(tab), kind=name, layer_id="L", layer_name="Layer", title=name, field="")
        base.update({key: value for key, value in args.items() if key == "field"})
        tab = model.with_row([tab], "m1", dict(kinds.get(name).make(base, **args), on=False))[0]
    # Nothing in a panel turns a count or a range on again: read as on, the range over its whole field.
    assert [row["on"] for row in tab["rows"]] == [True, True]
    assert (tab["rows"][1]["low"], tab["rows"][1]["high"]) == (0, 10)


def test_only_a_count_and_statistics_show_without_filtering_or_picking():
    assert [name for name in kinds.names() if kinds.shows_only(name)] == ["stat", "summary", "zone_values", "cloud_cut",
                                                                                 "clicked_object", "objects_alike"]
    assert not kinds.shows_only("unknown") and not kinds.shows_only(None) and not kinds.shows_only({})


def test_standalone_agent_imports_the_same_kinds_without_loading_qgis(tmp_path):
    root = Path(__file__).resolve().parents[4]
    script = '''import sys
sys.path.insert(0, sys.argv[1])
sys.path.append(sys.argv[2])  # filtermate_core, which core/domain imports by its top-level name here
from agent import widgets, tool_catalog
from modules import kinds
assert widgets.KINDS == kinds.names(dashboard=True)
assert next(t for t in tool_catalog.chat_tools() if t.name == "create_widget").input_schema["properties"]["kind"]["enum"] == [n for n in kinds.names() if n != "spatial"]
assert not {"qgis", "PyQt5", "PyQt6"}.intersection(sys.modules)
'''
    result = subprocess.run([sys.executable, "-c", script, str(root / "core"), str(root)], cwd=tmp_path,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
