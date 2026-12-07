# -*- coding: utf-8 -*-
"""The cut by extent of a web service layer is taken out of a filter on its own (audit P1, 2026-11-29): on a GeoPackage
``intersects_bbox`` is "no such function", and the copy read no feature, silently."""
import pytest

from filtermate_core.domain.source_capability import extent_expression, split_extent_subset

pytestmark = pytest.mark.unit

BOX = extent_expression(0, 0, 10, 20)


def test_no_cut_no_change():
    assert split_extent_subset('"num" < 5') == ('"num" < 5', None, True)
    assert split_extent_subset("") == ("", None, True)
    assert split_extent_subset(None) == ("", None, True)


@pytest.mark.parametrize("subset, rest", [
    (BOX, ""),
    (f"({BOX})", ""),
    (f'"num" < 5 AND {BOX}', '"num" < 5'),
    (f'({BOX}) AND ("num" < 5)', '"num" < 5'),
    (f'("a" = 1 OR "b" = 2) AND {BOX}', '("a" = 1 OR "b" = 2)'),
    (f'"a" = 1 AND {BOX} AND "b" = 2', '"a" = 1 AND "b" = 2'),
    (f'("num" < 5) AND ({BOX})', '"num" < 5'),
    (f'("a" = 1) AND ({BOX}) AND ("b" = 2)', '"a" = 1 AND "b" = 2'),
    (f'(("a" = 1) AND ({BOX})) AND ("b" = 2)', '"a" = 1 AND "b" = 2'),  # two cross filters, as combine_subset nests them
    (f'(({BOX}) AND ("a" = 1)) AND ("b" = 2)', '"a" = 1 AND "b" = 2'),
    (f'(("a" = 1 OR "b" = 2)) AND {BOX} AND "c" = 3', '("a" = 1 OR "b" = 2) AND "c" = 3'),
    (f'"a" = \')\' AND {BOX}', '"a" = \')\''),  # a parenthesis in a text is no parenthesis
    (f'(({BOX}))', ''),
    (f'("a" = 1 AND {BOX})', '"a" = 1'),
])
def test_the_cut_goes_and_the_filter_stays(subset, rest):
    kept, bounds, clean = split_extent_subset(subset)
    assert (kept, bounds, clean) == (rest, (0.0, 0.0, 10.0, 20.0), True)


@pytest.mark.parametrize("subset", [
    f'"a" = 1 OR {BOX}',
    f'"a" = 1 OR "b" = 2 AND {BOX}',  # reads "a" = 1 OR ("b" = 2 AND box): not a cut of the whole filter
    f"NOT {BOX}",
    f'"a" = 1\nOR "b" = 2 AND {BOX}',
    f'NOT ("x" = 1 AND ({BOX}) AND "y" = 2)',  # taken out of a NOT, the filter would keep what lies outside the box
    f'("w" AND ("x" OR "y" AND ({BOX}) AND "z"))',
])
def test_a_cut_that_cannot_be_taken_out_by_itself_is_said_so(subset):
    kept, bounds, clean = split_extent_subset(subset)
    assert clean is False and kept == subset.strip()


def test_an_or_inside_a_quote_or_a_group_does_not_count():
    kept, _bounds, clean = split_extent_subset(f"\"a\" = ' OR ' AND {BOX}")
    assert clean and kept == "\"a\" = ' OR '"


def test_two_cuts_by_extent_are_both_taken_out_and_meet_in_their_intersection():
    """Two cross filters from two sources, the second combined by AND: one box was read, the other left on the copy."""
    other = extent_expression(5, 5, 50, 50)
    kept, bounds, clean = split_extent_subset(f"(({BOX}) AND ({other})) AND (\"a\" = 1)")
    assert (kept, bounds, clean) == ('"a" = 1', (5.0, 5.0, 10.0, 20.0), True)
    far = extent_expression(100, 100, 200, 200)
    kept, bounds, clean = split_extent_subset(f"({BOX}) AND ({far})")
    assert clean and kept == "" and bounds[0] == bounds[2] and bounds[1] == bounds[3]  # they do not meet: no area


def test_a_box_written_another_way_is_not_taken_for_a_filter_that_can_be_dropped():
    clockwise = "intersects_bbox($geometry, geom_from_wkt('POLYGON((0 0, 0 1, 1 1, 1 0, 0 0))'))"
    kept, bounds, clean = split_extent_subset(f'"a" = 1 AND {clockwise}')
    assert clean is False and bounds is None  # recognised by its shape, not readable: the caller refuses
