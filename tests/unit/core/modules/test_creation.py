# -*- coding: utf-8 -*-
"""The rules of a panel made from the menu of « + » (docs/superpowers/specs/2026-12-22-creation-simplifiee-panneaux-
design.md): the field of its list, the panel a layer already explores in, a title of its own."""
import pytest

from core.modules import creation, model

pytestmark = pytest.mark.unit


def test_the_field_exploring_shows_is_the_field_of_the_list():
    exploring = {"single_selection_expression": '"nom"'}
    assert creation.shown_field(exploring, ["id", "nom"], "type", ["nom", "type"], "id") == "nom"
    assert creation.shown_field({"single_selection_expression": "nom"}, ["id", "nom"], "type", [], "id") == "nom"
    # An expression is not a field: the label of the layer
    exploring = {"single_selection_expression": "\"nom\" || ' ' || \"id\""}
    assert creation.shown_field(exploring, ["id", "nom", "type"], "type", ["nom", "type"], "id") == "type"


def test_without_a_label_the_first_text_then_the_key():
    assert creation.shown_field({}, ["id", "a"], "", ["a"], "id") == "a"
    assert creation.shown_field({}, ["id"], "", [], "id") == "id"
    assert creation.shown_field({"single_selection_expression": '"gone"'}, ["id"], "", [], "id") == "id"


def _panel(module_id, *rows):
    return {"id": module_id, "title": module_id, "rows": [dict(id=f"{module_id}.w{n}", kind=kind, layer_id=layer)
                                                          for n, (kind, layer) in enumerate(rows, 1)]}


def test_the_exploration_panel_is_the_first_with_a_choice_on_the_layer():
    modules = [_panel("m1", ("range", "L")), _panel("m2", ("pick", "M"), ("pick", "L")), _panel("m3", ("pick", "L"))]
    on = lambda layer: (lambda row: row["layer_id"] == layer)  # noqa: E731 - the layer of each row, by its id
    assert creation.exploration_panel(modules, "L", on("L")) == "m2"
    assert creation.exploration_panel(modules, "N", on("N")) is None


def test_a_title_taken_is_numbered():
    modules = [{"id": "m1", "title": "Aménités"}, {"id": "m2", "title": "Aménités 2"}]
    assert creation.unique_title(modules, "aménités") == "aménités 3"
    assert creation.unique_title(modules, "Zones") == "Zones"
    long = "x" * model.MAX_TITLE
    numbered = creation.unique_title([{"id": "m1", "title": long}], long + "yz")
    assert numbered == "x" * (model.MAX_TITLE - 2) + " 2" and len(numbered) <= model.MAX_TITLE


def test_the_widget_of_explore_is_a_list_of_one():
    widget = creation.explore_widget("L", "nom", "")
    assert widget == dict(kind="pick", layer="L", field="nom", key="nom", mode="single_selection")
    assert creation.explore_widget("L", "nom", "id")["key"] == "id"
