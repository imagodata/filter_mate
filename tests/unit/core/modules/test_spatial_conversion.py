"""A spatial list stored by 5.1.5 (a ``cross`` row) opens as a spatial filter."""
import json

import pytest

from core.modules import kinds, model, spatial
from core.modules.spatial import convert_cross

pytestmark = pytest.mark.unit

CROSS = dict(id="m1.w1", kind="cross", layer_id="zones", layer_name="Zones", title="Zone", field="", on=False,
             icon="layer.png", show_title=True, collapsed=True, key="id", display='"name"', chosen=[3, "a"],
             targets=[dict(layer_id="cables", layer_name="Cables", centroid=True)], predicates=["Are within"],
             buffer=12.5, filter_source=False)


def stored_module(*rows):
    return json.dumps({"version": 1, "modules": [{"id": "m1", "title": "Zones", "place": "bottom",
                                                  "icon": "filter_multi.png", "rows": list(rows), "applied": {}}]})


def test_a_cross_row_is_read_as_a_spatial_filter():
    (module,), _version = model.parse(stored_module(CROSS))
    (row,) = module["rows"]
    assert row["kind"] == "spatial" and row["mode"] == spatial.MULTIPLE
    assert (row["expression"], row["key"], row["chosen"]) == ('"name"', "id", [3, "a"])
    assert row["targets"] == [dict(layer_id="cables", layer_name="Cables", centroid=True)]
    assert row["settings"]["geometric_predicates"] == ["Are within"] and row["settings"]["buffer_value"] == 12.5
    assert row["settings"]["source_layer_combine_operator"] == row["settings"]["other_layers_combine_operator"] == ""
    assert row["filter_source"] is False
    assert {name: row[name] for name in ("id", "on", "icon", "title", "show_title", "collapsed", "layer_id")} == dict(
        id="m1.w1", on=False, icon="layer.png", title="Zone", show_title=True, collapsed=True, layer_id="zones")
    assert "display" not in row and "predicates" not in row and "buffer" not in row
    assert spatial.clean_spatial(row, {key: row[key] for key in ("id", "kind", "layer_id", "layer_name", "title",
                                                                "field")}) is not None


def test_a_cross_row_stored_before_filter_source_filters_its_source():
    old = {key: value for key, value in CROSS.items() if key != "filter_source"}
    (module,), _ = model.parse(stored_module(old))
    assert module["rows"][0]["filter_source"] is True


def test_key_numeric_follows_the_chosen_keys():
    assert convert_cross(CROSS, CROSS)["key_numeric"] is False  # [3, "a"]
    assert convert_cross(dict(CROSS, chosen=[3, 4.5]), CROSS)["key_numeric"] is True
    assert convert_cross(dict(CROSS, chosen=[]), CROSS)["key_numeric"] is True
    assert convert_cross(dict(CROSS, chosen=["a"]), CROSS)["key_numeric"] is False


def test_a_damaged_cross_row_is_still_dropped():
    (module,), _ = model.parse(stored_module(dict(CROSS, targets=[]), dict(CROSS, id="m1.w2", predicates=["Near"])))
    assert module["rows"] == []


def test_the_cross_kind_is_a_reader_only():
    descriptor = kinds.get("cross")
    row = descriptor.make(dict(id="m1.w1", kind="cross", layer_id="zones"), key="id", display='"n"',
                          targets=[dict(layer_id="cables", layer_name="Cables")], buffer=3)
    assert row["kind"] == "spatial" and row["settings"]["buffer_value"] == 3.0
    assert convert_cross(dict(CROSS, key=""), CROSS) is None
    assert spatial.summary_spatial(row, False)["targets"] == ["Cables"]
    assert descriptor.summary is spatial.summary_spatial


def test_an_unknown_kind_is_still_kept_verbatim():
    future = {"id": "m1.w9", "kind": "from_the_future", "deep": {"a": [1, 2]}}
    (module,), _ = model.parse(stored_module(future, CROSS))
    assert module["rows"][0] == future and module["rows"][1]["kind"] == "spatial"
