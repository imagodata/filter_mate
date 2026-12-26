# -*- coding: utf-8 -*-
"""What « Ask the agent about … » names a panel or a widget by (core/modules/agent_ask.py)."""
import pytest

from core.modules import agent_ask
from core.modules.map_choice import MAP_CHOICE

pytestmark = pytest.mark.unit

MODULES = [
    {"id": "m1", "title": "Sites", "rows": [
        {"id": "m1.w1", "kind": "values", "title": "Usages", "field": "usage", "layer_name": "Sites"},
        {"id": "m1.w2", "kind": "stat", "title": "", "field": "", "layer_name": "Sites"},
        {"id": "m1.w3", "kind": "range", "title": "", "field": "surface", "layer_name": "Sites"},
        {"id": "m1.w4", "kind": MAP_CHOICE, "title": "", "field": "", "layer_name": "Sites"},
        {"id": "m1.w5", "kind": "values", "title": "", "field": "", "layer_name": ""},
    ]},
    {"id": "m2", "title": "", "rows": []},
]


def test_a_panel_is_its_title_and_its_id():
    assert agent_ask.named(MODULES, "m1") == ("Sites", "m1")


def test_a_panel_without_a_title_is_its_id():
    assert agent_ask.named(MODULES, "m2") == ("m2", "m2")


@pytest.mark.parametrize("row_id, name", [
    ("m1.w1", "Usages"),  # its title
    ("m1.w3", "surface"),  # else its field
    ("m1.w2", "Sites"),  # else its layer, as its row shows it
    ("m1.w5", "m1.w5"),  # else its id
])
def test_a_widget_is_the_name_its_row_shows_and_its_id(row_id, name):
    assert agent_ask.named(MODULES, "m1", row_id) == (name, row_id)


@pytest.mark.parametrize("module_id, row_id", [("m9", ""), ("m9", "m9.w1"), ("m1", "m1.w9"), ("m2", "m1.w1")])
def test_what_is_gone_is_not_named(module_id, row_id):
    assert agent_ask.named(MODULES, module_id, row_id) is None


def test_what_was_chosen_on_the_map_is_no_widget_to_ask_about():
    assert agent_ask.named(MODULES, "m1", "m1.w4") is None


@pytest.mark.parametrize("row_id, parts", [
    ("m1", ("m1", "")), ("m1.w3", ("m1", "m1.w3")), ("m12.w40", ("m12", "m12.w40")), ("", ("", "")), (None, ("", "")),
])
def test_an_id_says_its_panel_whatever_panel_shows_the_widget(row_id, parts):
    assert agent_ask.parts(row_id) == parts


def test_a_name_is_written_on_one_line_without_the_marks_that_go_around_it():
    modules = [{"id": "m1", "title": "Sites «\n “du” \"sud\" » „là“ 「ici」", "rows": [
        {"id": "m1.w1", "kind": "values", "title": "", "field": "x" * 200, "layer_name": ""},
        {"id": "m1.w2", "kind": "values", "title": "Bâti (2024) & {x}", "field": "", "layer_name": ""}]}]
    assert agent_ask.named(modules, "m1") == ("Sites du sud là ici", "m1")
    assert agent_ask.named(modules, "m1", "m1.w2") == ("Bâti (2024) & {x}", "m1.w2")  # brackets and braces stay
    name = agent_ask.named(modules, "m1", "m1.w1")[0]
    assert len(name) == agent_ask.MOST_LETTERS and name.endswith("…")
