# -*- coding: utf-8 -*-
"""What the choices of a duo leave on the layers of its project (core/modules/facets.py)."""
import pytest

from core.modules.facets import Criterion, Facets, Follow, Link, crossed, from_the_top, holding, linked, subject_of

pytestmark = pytest.mark.unit

# Two districts; places 10 to 14, the first three in the first district; visits of those places; trees of no one.
COLUMNS = {
    ("q", "id"): {1: 1, 2: 2},
    ("l", "id"): {10: 10, 11: 11, 12: 12, 13: 13, 14: 14},
    ("l", "quartier_id"): {10: 1, 11: 1, 12: 1, 13: 2, 14: None},
    ("v", "lieu_id"): {100: 10, 101: 10, 102: 11, 103: 13, 104: 12, 105: None},
}
LAYERS = {"q": frozenset({1, 2}), "l": frozenset(range(10, 15)), "v": frozenset(range(100, 106)),
          "a": frozenset({1000, 1001})}
LINKS = (Link("q", "id", "l", "quartier_id"), Link("l", "id", "v", "lieu_id"))


def facets(*criteria, subject="l", links=LINKS):
    return Facets(LAYERS, links, lambda layer, field: COLUMNS[layer, field],
                  [Criterion(row, layer, frozenset(ids)) for row, layer, ids in criteria], subject)


def test_nothing_chosen_asks_nothing():
    found = facets()
    assert found.restricted() == {} and found.follows() == []
    assert found.kept("l") is None and found.left("l") == LAYERS["l"]


def test_a_district_keeps_its_places_then_their_visits():
    found = facets(("w1", "q", {1}))
    assert found.kept("q") == {1} and found.kept("l") == {10, 11, 12} and found.kept("v") == {100, 101, 102, 104}
    assert found.kept("a") is None  # linked to nothing: left alone
    assert found.follows() == [Follow("l", "quartier_id", (1,)), Follow("v", "lieu_id", (10, 11, 12))]


def test_a_widget_counts_what_every_choice_but_its_own_leaves():
    found = facets(("w1", "q", {1}), ("w2", "l", {10, 13}))
    assert found.kept("l") == {10}
    assert found.kept("l", without=["w2"]) == {10, 11, 12}
    assert found.kept("l", without=["w1"]) == {10, 13}
    assert found.kept("l", without=["w1", "w2"]) is None


def test_a_choice_on_the_places_leaves_the_districts_alone():
    found = facets(("w2", "l", {13}))
    assert found.kept("q") is None and found.kept("v") == {103}


def test_a_choice_on_the_visits_keeps_the_places_that_have_one():
    found = facets(("w3", "v", {100, 103, 105}))
    assert found.kept("l") == {10, 13} and found.kept("v") == {100, 103, 105}  # the visit of no place is chosen too
    assert found.kept("q") is None
    assert found.follows() == [Follow("l", "id", (10, 13))]  # the visits have their own filter already


def test_the_layers_under_one_place_follow_what_the_others_ask():
    """Two layers under the places: what is chosen in one reaches the other through the places, and not itself."""
    columns = {**COLUMNS, ("p", "lieu_id"): {200: 10, 201: 11, 202: 13, 203: None}}
    layers = dict(LAYERS, p=frozenset({200, 201, 202, 203}))
    links = LINKS + (Link("l", "id", "p", "lieu_id"),)
    found = Facets(layers, links, lambda layer, field: columns[layer, field],
                   [Criterion("w3", "v", frozenset({100, 103, 105})), Criterion("w4", "p", frozenset({200, 201}))], "l")
    assert found.kept("l") == {10} and found.kept("v") == {100} and found.kept("p") == {200}
    assert found.kept("v", without=["w4"]) == {100, 103, 105} and found.kept("p", without=["w4"]) == {200, 202}
    assert found.follows(["w4"]) == [Follow("l", "id", (10, 13)), Follow("p", "lieu_id", (10, 13))]


def test_the_choices_above_and_under_the_subject_are_crossed():
    found = facets(("w1", "q", {1}), ("w3", "v", {100, 103}))
    assert found.kept("l") == {10} and found.kept("v") == {100}
    assert found.kept("v", without=["w3"]) == {100, 101, 102, 104}


def test_the_subject_decides_what_goes_up():
    found = facets(("w2", "l", {13}), subject="q")
    assert found.kept("q") == {2}


def test_a_choice_that_keeps_nothing_is_not_no_choice():
    found = facets(("w2", "l", ()))
    assert found.kept("l") == frozenset() and found.kept("v") == frozenset()
    assert found.follows() == [Follow("v", "lieu_id", ())]


def test_a_key_is_the_same_as_a_number_and_as_a_text():
    assert holding({1: 12, 2: 13, 3: None}, [12.0]) == {1}
    assert holding({1: "12", 2: "13", 3: None}, [12]) == {1}
    assert holding({1: 12, 2: 13}, ["13"]) == {2}
    assert holding({1: 12}, [None]) == set() and holding({}, [1]) == set()


def test_the_layers_come_after_their_parents_and_a_loop_ends():
    assert from_the_top(["v", "a", "l", "q"], LINKS) == ["a", "q", "l", "v"]
    loop = (Link("x", "a", "y", "b"), Link("y", "c", "x", "d"))
    assert sorted(from_the_top(["x", "y"], loop)) == ["x", "y"]


def test_the_subject_of_a_duo():
    # A list of districts and of places above, types and openings of the places below
    assert subject_of([("q", True), ("l", True), ("l", False), ("l", False)], LINKS) == "l"
    # Statuses of the visits, results on the places: as many, the places are above
    assert subject_of([("v", False), ("l", False)], LINKS) == "l"
    assert subject_of([("q", True), ("v", False), ("v", False), ("l", False)], LINKS) == "v"
    assert subject_of([("q", True), ("l", True)], LINKS) == "l"  # only lists: the last one
    assert subject_of([], LINKS) == ""


def test_a_link_every_feature_satisfies_writes_nothing():
    found = facets(("w1", "q", {1, 2}))
    assert found.kept("l") == {10, 11, 12, 13}  # 14 is in no district
    links = (Link("l", "id", "v", "lieu_id"),)
    columns = {("l", "id"): {10: 10, 11: 11}, ("v", "lieu_id"): {100: "10", 101: "11"}}
    layers = {"l": frozenset({10, 11}), "v": frozenset({100, 101})}

    def asked(ids):
        return Facets(layers, links, lambda layer, field: columns[layer, field],
                      [Criterion("w", "l", frozenset(ids))], "l").follows()
    assert asked({10, 11}) == []
    assert asked({10}) == [Follow("v", "lieu_id", ("10",))]  # written as the visits hold it


def test_filter_leaves_out_the_choices_it_cannot_write():
    found = facets(("w1", "q", {1}), ("w2", "l", {13}))
    assert Follow("v", "lieu_id", (13,)) not in found.follows() and found.kept("l") == frozenset()
    assert found.follows(without=["w2"]) == facets(("w1", "q", {1})).follows()


def test_each_panel_asks_its_own_question_of_the_visits():
    upper, lower = facets(("u", "v", {100})), facets(("w", "v", {101}))
    assert crossed([upper, lower], "v") == frozenset()  # no visit is both
    assert crossed([upper, lower], "l") == {10}  # its place has one of each, as their two filters will say
    assert crossed([upper, lower], "l", without=["u"]) == lower.kept("l")
    assert crossed([upper, lower], "q") is None and crossed([], "l") is None


def test_links_lead_from_a_layer_to_another_up_and_down():
    """A choice on the visits changes what is kept of the districts, through the places; not of a layer no link
    reaches (what Filter made of a choice on it is not taken back with theirs, review of 20/12/2026)."""
    links = (Link("districts", "id", "places", "district"), Link("places", "id", "visits", "place"))
    assert linked(links, "visits", "districts") and linked(links, "districts", "visits")
    assert linked(links, "places", "places") and linked((), "places", "places")
    assert not linked(links, "visits", "roads") and not linked((), "places", "visits")


# Structures 1 to 6 along a street, cables from one to the next; the last cable ends at a house, which is no structure.
ENDS = {
    ("s", "id"): {1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 6},
    ("c", "start_id"): {11: 1, 12: 2, 13: 3, 14: 4, 15: 5},
    ("c", "end_id"): {11: 2, 12: 3, 13: 4, 14: 5, 15: None},
    ("b", "structure_id"): {21: 1, 22: 3, 23: 6},
}
STREET = {"s": frozenset(range(1, 7)), "c": frozenset(range(11, 16)), "b": frozenset({21, 22, 23})}
BOTH_ENDS = (Link("s", "id", "c", "start_id"), Link("s", "id", "c", "end_id"))


def street(*criteria, subject="s", links=BOTH_ENDS):
    return Facets(STREET, links, lambda layer, field: ENDS[layer, field],
                  [Criterion(row, layer, frozenset(ids)) for row, layer, ids in criteria], subject)


def test_two_links_between_the_same_layers_keep_the_structures_of_either_end():
    """A cable holds the structure it starts from and the one it ends at: two links between the same two layers are
    one relation. A status of the cables keeps those cables, and the structures at either end of one (it kept no cable
    and no structure: each link asked the cables for what the other gave, 21/12/2026)."""
    found = street(("w", "c", {11, 13}))
    assert found.kept("c") == {11, 13} and found.kept("s") == {1, 2, 3, 4}
    assert found.follows() == [Follow("s", "id", (1, 2, 3, 4))]  # one condition: no structure is at both ends
    assert street(("w", "c", {15})).kept("s") == {5}  # the end that is no structure keeps none


def test_two_links_between_the_same_layers_keep_the_cables_of_either_end():
    found = street(("w", "s", {3}))
    assert found.kept("s") == {3} and found.kept("c") == {12, 13}  # the one that ends there, the one that starts there
    assert found.follows() == [Follow("c", "start_id", (3,), (("end_id", (3,)),))]
    assert street(("w", "s", {3}), subject="c").kept("c") == {12, 13}
    assert street(("w", "s", {6})).kept("c") == frozenset()
    assert street(("w", "s", {6})).follows() == [Follow("c", "start_id", (), (("end_id", ()),))]


def test_two_links_between_the_same_layers_write_nothing_when_every_feature_stays():
    """Every cable has an end among the structures chosen: no condition, though no end alone holds them all."""
    found = street(("w", "s", {1, 3, 5}))
    assert found.kept("c") == STREET["c"] and found.follows() == []


def test_two_links_between_the_same_layers_reach_the_other_layers_of_the_parent():
    """The boxes of the structures: a status of the cables keeps the boxes of their ends, a box the cables at either end
    of its structure; the choice made on the cables does not come back at them."""
    links = BOTH_ENDS + (Link("s", "id", "b", "structure_id"),)
    found = street(("w", "c", {12, 13}), links=links)
    assert found.kept("c") == {12, 13} and found.kept("s") == {2, 3, 4} and found.kept("b") == {22}
    assert found.follows() == [Follow("s", "id", (2, 3, 4)), Follow("b", "structure_id", (3,))]
    found = street(("w", "b", {21}), links=links)
    assert found.kept("s") == {1} and found.kept("c") == {11} and found.kept("b") == {21}
    crossed_ = street(("w", "c", {12, 13}), ("x", "b", {21, 22}), links=links)
    assert crossed_.kept("s") == {3} and crossed_.kept("c") == {12, 13} and crossed_.kept("b") == {22}


def test_two_links_between_the_same_layers_by_two_keys_of_the_parent():
    """A cable holds the id of its start and the code of its end: the structures are asked for either key."""
    columns = {**ENDS, ("s", "code"): {1: "a", 2: "b", 3: "c", 4: "d", 5: "e", 6: "f"},
               ("c", "end_code"): {11: "b", 12: "c", 13: "d", 14: "e", 15: None}}
    links = (Link("s", "id", "c", "start_id"), Link("s", "code", "c", "end_code"))
    found = Facets(STREET, links, lambda layer, field: columns[layer, field], [Criterion("w", "c", frozenset({11}))], "s")
    assert found.kept("s") == {1, 2}
    assert found.follows() == [Follow("s", "id", (1,), (("code", ("b",)),))]
