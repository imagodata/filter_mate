# -*- coding: utf-8 -*-
"""apply_filter on a web layer cut to an area keeps the cut (2026-11-29): the filter is written with the expression that cut
it, whatever the operator, and the cut is not told as a filter replaced."""
import pytest

from filtermate_api.filter_combine import combined, work_area
from filtermate_core.domain.source_capability import extent_expression

pytestmark = pytest.mark.unit

BOX = extent_expression(0, 0, 10, 20)


def test_a_new_filter_keeps_the_cut():
    applied, replaced = combined(BOX, '"a" = 1', None)
    assert applied == f'("a" = 1) AND {BOX}' and replaced == ""


def test_the_filter_of_the_user_is_replaced_and_the_cut_is_not_said_replaced():
    applied, replaced = combined(f'"x" = 1 AND {BOX}', '"a" = 2', None)
    assert applied == f'("a" = 2) AND {BOX}' and replaced == '"x" = 1'


def test_an_operator_narrows_the_filter_not_the_cut():
    applied, replaced = combined(f'("x" = 1) AND ({BOX})', '"a" = 2', "AND")
    assert applied == f'(("x" = 1) AND ("a" = 2)) AND {BOX}' and replaced == ""


def test_an_empty_condition_leaves_the_cut_alone_as_text():
    applied, _replaced = combined(BOX, "", None)
    assert applied == BOX and isinstance(applied, str)


def test_no_cut_no_change():
    assert combined('"x" = 1', '"a" = 2', "AND") == ('("x" = 1) AND ("a" = 2)', "")
    assert combined(None, '"a" = 2', None) == ('"a" = 2', "")


# 2026-12-25: a cross filter in « Replace » writes a list of keys, or its own extent, over the cut of the work area.
KEYS, CROSSED = '"id" IN (1, 2)', extent_expression(5, 5, 90, 90)


@pytest.mark.parametrize("previous, told", [
    (KEYS, KEYS), (f'("x" = 1) AND {BOX}', '"x" = 1'), (BOX, ""),
    (f'("x" = 1) AND {CROSSED}', f'("x" = 1) AND {CROSSED}'),  # the extent of the cross filter goes with it: told
    (f"({BOX}) OR ({KEYS})", f"({BOX}) OR ({KEYS})"),  # what the dock writes for « Add »: no cut to take out of it
])
def test_a_filter_that_replaces_another_goes_back_to_the_work_area(previous, told):
    applied, replaced = combined(previous, '"a" = 2', None, BOX)
    assert applied == f'("a" = 2) AND {BOX}' and replaced.strip("()") == told.strip("()")


def test_a_filter_widened_stays_in_the_work_area_and_one_narrowed_is_untouched():
    assert combined(KEYS, '"a" = 2', "OR", BOX)[0] == f'(({KEYS}) OR ("a" = 2)) AND {BOX}'
    assert combined(KEYS, '"a" = 2', "AND", BOX)[0] == f'({KEYS}) AND ("a" = 2)'
    assert combined(f"({KEYS}) AND {CROSSED}", '"a" = 2', "OR", BOX)[0].endswith(f"AND {CROSSED}")
    added = f"({BOX}) OR ({KEYS})"
    assert combined(added, '"a" = 2', "OR", BOX)[0] == f'({added}) OR (("a" = 2) AND {BOX})'


def test_the_work_area_is_asked_of_the_accessor_when_it_knows_one():
    class Knows:
        work_area_cut = staticmethod(lambda layer: BOX if layer == "wfs" else "")

    assert work_area(Knows(), "wfs") == BOX and work_area(Knows(), "roads") == "" and work_area(object(), "wfs") == ""
