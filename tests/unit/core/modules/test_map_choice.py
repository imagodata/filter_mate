# -*- coding: utf-8 -*-
"""What is chosen on the map for a panel: a row without a widget, that filters, resets and travels as the others."""
import json

import pytest

from core.modules import apply_plan, criteria, kinds, model, split
from core.modules.errors import WidgetError
from core.modules.map_choice import CHUNK, MAP_CHOICE, MAX_KEYS

pytestmark = pytest.mark.unit
BASE = {"id": "m1.w9", "kind": MAP_CHOICE, "layer_id": "L", "layer_name": "Places", "field": "id", "title": "On the map"}


def choice(chosen=(), **more):
    return kinds.get(MAP_CHOICE).make(dict(BASE, **more), chosen=chosen)


def condition(row):
    return kinds.get(MAP_CHOICE).condition(row, lambda name: f'"{name}"', lambda value: json.dumps(value))


def panel(*rows):
    base = dict(id="m1.w1", kind="range", layer_id="L", layer_name="Places", title="n", field="n")
    tab = dict(model.make_module([], "Zones"), id="m1")
    tab = model.with_row([tab], "m1", kinds.get("range").make(base, field="n", minimum=0, maximum=10))[0]
    for row in rows:
        tab = model.with_row([tab], "m1", row)[0]
    return tab


def test_it_is_a_choice_without_a_widget_nobody_is_offered():
    assert kinds.hidden(MAP_CHOICE) and not kinds.hidden("range") and not kinds.hidden("unknown")
    assert MAP_CHOICE not in kinds.names() and MAP_CHOICE not in kinds.names(dashboard=True)


def test_the_keys_are_written_once_in_the_order_given_and_only_what_a_key_holds():
    assert choice([3, 1, 3, "a", None, True, 2.5, float("nan"), "a"])["chosen"] == [3, 1, "a", 2.5]


def test_the_condition_names_the_keys_in_lists_short_enough_for_every_database():
    assert condition(choice([1, 2])) == '"id" IN (1, 2)'
    assert condition(choice([])) == ""
    long = condition(choice(range(CHUNK + 1)))
    assert long.startswith('("id" IN (0, ') and long.endswith(f' OR "id" IN ({CHUNK}))')


def test_too_many_keys_are_refused_rather_than_cut():
    with pytest.raises(WidgetError):
        choice(range(MAX_KEYS + 1))
    stored = dict(BASE, chosen=list(range(MAX_KEYS + 1)))
    assert kinds.get(MAP_CHOICE).clean(stored, dict(BASE)) is None
    with pytest.raises(WidgetError):
        choice([1], field="")


def test_a_damaged_project_is_read_with_its_widgets_first_and_no_more_choices_than_widgets():
    tab = panel()
    many = [choice([number], id=f"m1.w{number + 20}") for number in range(30)]
    read = model.parse(json.dumps({"version": 1, "modules": [dict(tab, rows=many + tab["rows"])]}))[0][0]
    assert [row["kind"] for row in read["rows"]] == ["range"] + [MAP_CHOICE] * model.MAX_ROWS


def test_the_agent_is_not_told_of_a_widget_that_is_none():
    from core.agent.request_context import modules_part
    assert MAP_CHOICE in json.dumps(panel(choice([1]))["rows"]) and MAP_CHOICE not in modules_part([panel(choice([1]))])


def test_it_stays_after_the_widgets_and_takes_no_place_among_them():
    tab = panel(choice([1]))
    later = dict(id="m1.w2", kind="stat", layer_id="L", layer_name="Places", title="count", field="")
    tab = model.with_row([tab], "m1", kinds.get("stat").make(later))[0]
    assert [row["id"] for row in tab["rows"]] == ["m1.w1", "m1.w2", "m1.w9"]
    assert [row["id"] for row in model.widget_rows(tab["rows"])] == ["m1.w1", "m1.w2"]


def test_a_full_panel_still_keeps_what_is_chosen_on_the_map():
    tab = panel()
    for number in range(2, model.MAX_ROWS + 1):
        base = dict(id=f"m1.w{number + 20}", kind="stat", layer_id="L", layer_name="Places", title="", field="")
        tab = model.with_row([tab], "m1", kinds.get("stat").make(base))[0]
    tab = model.with_row([tab], "m1", choice([1]))[0]
    assert len(model.widget_rows(tab["rows"])) == model.MAX_ROWS and tab["rows"][-1]["kind"] == MAP_CHOICE


def test_the_project_gives_it_back_as_it_was():
    tab = panel(choice([4, "b"]))
    again = model.parse(model.dumps([tab]))[0]
    assert again[0]["rows"][-1]["chosen"] == [4, "b"]


def test_the_band_says_how_many_and_nothing_for_none():
    said = criteria.criteria(panel(choice([4, 5])))
    assert [entry.text for entry in said] == ["On the map: 2"] and said[0].row_id == "m1.w9"
    assert criteria.criteria(panel(choice([]))) == []


def test_reset_chooses_nothing_there_either():
    tab = panel(choice([4, 5]))
    assert model.neutral(tab)["rows"][-1]["chosen"] == []


def test_it_counts_among_the_settings_filter_applies():
    before, after = panel(choice([])), panel(choice([4]))
    assert apply_plan.settings(before) != apply_plan.settings(after)


def test_it_never_makes_a_panel_long_enough_to_split():
    tab = panel(choice([1]))
    assert split.proposal(tab, room=5) is None
