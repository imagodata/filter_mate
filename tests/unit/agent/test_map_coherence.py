# -*- coding: utf-8 -*-
"""The rule for what the agent adds to a map: its place in the tree, its first colour (core/agent/map_coherence.py)."""
import pytest

from core.agent import map_coherence as rule
from core.agent import palettes

pytestmark = pytest.mark.unit

P, L, G, C, R, B = rule.POINT, rule.LINE, rule.POLYGON, rule.CLOUD, rule.RASTER, rule.BACKDROP


def test_the_level_of_a_layer_is_its_kind():
    assert rule.level_of("vector", "point") == P and rule.level_of("vector", "line") == L
    assert rule.level_of("vector", "polygon") == G and rule.level_of("point_cloud") == C
    assert rule.level_of("raster") == R and rule.level_of("raster", drawn_by_service=True) == B
    assert rule.level_of("vector", "") is None  # a table has no place of its own
    assert rule.level_of("vector", "polygon", drawn_by_service=True) == B
    assert rule.level_of("vector_tile") == B and rule.level_of("mesh") == R and rule.level_of("other") == R


def test_a_layer_goes_just_above_the_first_of_its_level_or_a_lower_one():
    tree = [P, L, G, R, B]
    assert rule.insert_index(L, tree) == 1       # the newest lines are over the older ones, under the points
    assert rule.insert_index(P, tree) == 0
    assert rule.insert_index(G, tree) == 2
    assert rule.insert_index(R, tree) == 3
    assert rule.insert_index(B, tree) == 4       # a new basemap is seen: over the one it replaces
    assert rule.insert_index(P, []) == 0
    assert rule.insert_index(G, [P, L]) == 2     # nothing under it: last


def test_a_child_with_no_level_never_decides_where_a_layer_goes():
    assert rule.insert_index(L, [None, P, None, G, None]) == 3
    # nothing to compare with: at the top, where what is not known cannot hide it
    assert rule.insert_index(L, [None, None]) == 0 and rule.insert_index(L, []) == 0


def test_a_tree_the_user_ordered_otherwise_is_not_made_worse():
    # polygons over points: lines go over the polygons (index 0), none of the user's layers is moved
    tree = [G, P]
    index = rule.insert_index(L, tree)
    assert index == 0
    assert rule.in_order([P, L, G, R, B]) and not rule.in_order([G, P]) and rule.in_order([None, P, None, B])


def test_a_group_counts_as_its_topmost_kind():
    assert rule.group_level([R, B]) == R and rule.group_level([G, P]) == P and rule.group_level([None]) is None


def test_where_a_layer_went_is_told_by_its_neighbours():
    assert rule.place_words("Points", "Roads") == "between 'Points' and 'Roads'"
    assert rule.place_words("", "Roads") == "at the top, over 'Roads'"
    assert rule.place_words("Basemap", "") == "at the bottom, under 'Basemap'"
    assert rule.place_words("", "") == "alone in the tree"


@pytest.mark.parametrize("backdrops, background, variant", [
    (["Carto Dark https://basemaps.cartocdn.com/dark_all/{z}/{x}/{y}.png"], "#ffffff", "dark"),
    (["Esri Light Gray (neutral)"], "#000000", "light"),
    (["IGN aerial photographs (France)"], "#ffffff", "dark"),
    (["Google Satellite"], "#ffffff", "dark"),
    (["OpenStreetMap"], "#ffffff", "light"),
    (["IGN Plan (France)"], "#ffffff", "light"),
    (["something unknown"], "#000000", "light"),  # a basemap that says nothing is a street map, over the background
    (["Esri Light Gray", "Google Satellite"], "#ffffff", "light"),  # the one on top decides
    ([], "#101010", "dark"), ([], "#ffffff", "light"), ([], "not a colour", "light"),
    (["Planet basemap"], "#ffffff", "light"), (["Mapbox satellite-streets"], "#ffffff", "dark"),
    (["Orthophoto plan"], "#ffffff", "dark"),
    ([], "#808080", "light"), ([], "#a0a0a0", "light"), ([], "#303030", "dark"),  # a mid grey is a light map
])
def test_the_variant_follows_what_is_under_the_data(backdrops, background, variant):
    assert rule.backdrop_variant(backdrops, background) == variant


def test_the_first_colour_is_one_no_layer_uses():
    first = rule.start_colors([], "light")[0]
    assert first == palettes.PALETTES["filtermate"].colors[0]
    second = rule.start_colors([first], "light")[0]
    assert second != first and rule.nearest(second, [first]) >= rule.DISTINCT
    # a shade of an used colour is the same colour
    assert rule.start_colors(["#2b79d7"], "light")[0] != first


def test_colours_chosen_together_differ_and_follow_the_variant():
    light = rule.start_colors([], "light", 3)
    dark = rule.start_colors([], "dark", 3)
    assert len(set(light)) == 3 and len(set(dark)) == 3 and light != dark
    assert set(dark) <= set(palettes.PALETTES["filtermate"].dark)


def test_more_colours_than_the_palette_has_is_still_an_answer():
    assert len(rule.start_colors([], "light", 12)) == 12  # the nine and later ones are the farthest left, never an error


def test_a_full_map_gets_the_colour_farthest_from_the_others():
    every = list(palettes.PALETTES["filtermate"].colors)
    pick = rule.start_colors(every, "light")[0]
    assert pick in every  # all are taken: the least bad one, never an invented colour


def test_the_look_of_a_polygon_is_tinted():
    assert rule.look_of("polygon") == "outlined" and rule.look_of("line") == "flat" and rule.look_of("point") == "flat"


@pytest.mark.parametrize("info, words", [
    ({"renderer": "singleSymbol", "color": "#2a78d6"}, "single #2a78d6"),
    ({"renderer": "categorizedSymbol", "field": "nature", "classes": 6, "color": "#2a78d6"},
     "categorized by nature (6), from #2a78d6"),
    ({"renderer": "graduatedSymbol", "field": "pop", "classes": 5, "opacity": 0.6}, "graduated by pop (5), opacity 0.6"),
    ({"renderer": "singleSymbol", "color": "#111111", "labels": "name"}, "single #111111, labels name"),
    ({"renderer": "singlebandpseudocolor", "color": "#3f8f4f"}, "pseudocolor, from #3f8f4f"),
    ({}, ""),
])
def test_a_style_in_a_few_words(info, words):
    assert rule.style_words(info) == words


def test_what_was_done_is_one_sentence():
    assert rule.Arranged("at the top", "#2a78d6, flat").words() == "placed at the top; styled #2a78d6, flat"
    assert rule.Arranged("at the top", "").words() == "placed at the top" and rule.Arranged().words() == ""
