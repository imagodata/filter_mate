# -*- coding: utf-8 -*-
"""« Similar objects » (``core/modules/similar_objects.py``): what a search found, shown as alike as the card asks; the
objects the user rejects, by their print."""
import pytest

from core.modules import kinds, model, widget_types
from core.modules.similar_objects import (
    LIKENESS, MAX_FOUND, SIMILAR_OBJECTS, cleared, kept, make_similar_objects, near_moved, print_of, searched, shown,
    toggled, with_likeness, with_near,
)

pytestmark = pytest.mark.unit
BASE = dict(id="m1.w2", kind=SIMILAR_OBJECTS, layer_id="o", layer_name="Ortho", field="", title="Similar objects")
ROOF = "Polygon ((0 0, 10 0, 10 8, 0 8, 0 0))"


def square(x, side=8):
    return f"Polygon (({x} 0, {x + side} 0, {x + side} {side}, {x} {side}, {x} 0))"


FOUND = [dict(wkt=square(20), area=64.0, score=0.71), dict(wkt=square(40), area=60.0, score=0.93),
         dict(wkt=square(60), area=70.0, score=0.62)]


def test_a_new_card_found_nothing_and_shows_those_as_alike_as_the_bench_chose():
    made = make_similar_objects(BASE)
    assert (made["likeness"], made["found"], made["rejected"], made["searched_from"], made["field"]) == (
        LIKENESS, [], [], "", "")
    assert make_similar_objects(BASE, likeness=75)["likeness"] == 76  # on a step of the slider
    assert make_similar_objects(BASE, likeness=10)["likeness"] == 60
    assert make_similar_objects(BASE, likeness=200)["likeness"] == 92
    assert make_similar_objects(BASE, likeness="a lot")["likeness"] == LIKENESS


def test_a_search_is_ranked_by_likeness_and_the_slider_hides_those_less_alike():
    held = searched(make_similar_objects(BASE), ROOF, FOUND)
    assert [item["score"] for item in held["found"]] == [0.93, 0.71, 0.62] and held["searched_from"] == ROOF
    assert [item["score"] for _index, item in shown(held)] == [0.93, 0.71]  # 68 %
    assert [item["score"] for item in kept(with_likeness(held, 60))] == [0.93, 0.71, 0.62]
    assert kinds.get(SIMILAR_OBJECTS).summary(held, False) == {
        "likeness": 68, "found": 3, "kept": 2, "scored": True, "near": 0}


def test_the_colour_scores_nothing_all_it_found_is_shown_nearest_first():
    found = [dict(wkt=square(20), area=64.0), dict(wkt=square(40), area=60.0, score=None)]
    held = with_likeness(searched(make_similar_objects(BASE), ROOF, found), 92)
    assert [item["wkt"] for item in kept(held)] == [square(20), square(40)]
    assert not kinds.get(SIMILAR_OBJECTS).summary(held, False)["scored"]


def test_an_object_rejected_is_no_longer_kept_and_stays_so_when_found_again():
    held = toggled(searched(make_similar_objects(BASE), ROOF, FOUND), 1)
    assert held["rejected"] == [print_of(square(20))] and [item["score"] for item in kept(held)] == [0.93]
    again = searched(held, ROOF, FOUND[:2])
    assert [item["score"] for item in kept(again)] == [0.93]
    assert toggled(held, 1)["rejected"] == [] and toggled(held, 9) == held
    assert searched(held, ROOF, FOUND[1:2])["rejected"] == []  # an object no longer found: its rejection goes


def test_what_is_stored_wrong_is_left_out():
    clean = kinds.get(SIMILAR_OBJECTS).clean
    stored = dict(BASE, found=[dict(wkt=42), dict(wkt=ROOF, area=-3.0, score=4.0), "x"],
                  rejected=["nope", 3, print_of(ROOF)], searched_from=7)
    held = clean(stored, BASE)
    assert held["found"] == [dict(wkt=ROOF, area=None, score=None)] and held["rejected"] == [print_of(ROOF)]
    assert held["searched_from"] == ""
    many = [dict(wkt=square(10 * index), score=0.7) for index in range(MAX_FOUND + 5)]
    assert len(searched(make_similar_objects(BASE), ROOF, many)["found"]) == MAX_FOUND
    assert cleared(searched(make_similar_objects(BASE), ROOF, FOUND))["found"] == []


def test_the_most_alike_are_kept_when_a_search_finds_more_than_the_card_holds():
    many = [dict(wkt=square(10 * index), score=0.61) for index in range(MAX_FOUND + 6)] + [dict(wkt=ROOF, score=0.95)]
    held = searched(make_similar_objects(BASE), ROOF, many)  # nearest first: the most alike comes last
    assert len(held["found"]) == MAX_FOUND and held["found"][0] == dict(wkt=ROOF, area=None, score=0.95)
    assert [item["score"] for _index, item in shown(held)] == [0.95]


def test_a_search_shows_only_and_what_the_user_changes_are_the_choices_of_the_card():
    assert kinds.shows_only(SIMILAR_OBJECTS) and kinds.get(SIMILAR_OBJECTS).condition is None
    assert not kinds.filters(SIMILAR_OBJECTS)
    assert SIMILAR_OBJECTS in widget_types.PICTURE_KINDS and SIMILAR_OBJECTS in widget_types.NO_FEATURES
    made = make_similar_objects(BASE)
    held = searched(made, ROOF, FOUND)
    assert model.shows_only(made, held)
    assert not model.shows_only(held, toggled(held, 0)) and not model.shows_only(held, with_likeness(held, 80))


def test_keep_nearby_holds_one_distance_of_the_mockup_and_says_when_what_it_chooses_moves():
    made = make_similar_objects(BASE)
    assert made["near"] == 0 and make_similar_objects(BASE, near=25)["near"] == 25
    assert [with_near(made, value)["near"] for value in (10, 50, 30, "25", None, True)] == [10, 50, 0, 0, 0, 0]
    held = searched(made, ROOF, FOUND)
    assert not near_moved(made, held)  # no distance: the objects found choose nothing
    near = with_near(held, 25)
    assert near_moved(held, near) and near_moved(near, with_near(near, 0)) and near_moved(None, near)
    assert near_moved(near, toggled(near, 0))  # an object rejected leaves what it chose
    assert not near_moved(near, with_likeness(near, 70))  # the same objects shown
    assert near_moved(near, with_likeness(near, 92))
    other = searched(cleared(near), "POLYGON((0 0,4 0,4 4,0 4,0 0))", [])
    assert near_moved(near, cleared(near)) and near_moved(cleared(near), other)  # another click, nothing like it
    assert not near_moved(near, searched(near, ROOF, FOUND)) and not near_moved(held, cleared(held))
    assert not model.shows_only(held, near) and kinds.get(SIMILAR_OBJECTS).summary(near, False)["near"] == 25
