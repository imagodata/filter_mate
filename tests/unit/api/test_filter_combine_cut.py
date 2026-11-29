# -*- coding: utf-8 -*-
"""apply_filter on a web layer cut to an area keeps the cut (2026-11-29): the filter is written with the expression that cut
it, whatever the operator, and the cut is not told as a filter replaced."""
import pytest

from filtermate_api.filter_combine import combined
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
