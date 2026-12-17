# -*- coding: utf-8 -*-
"""The filter of a raster in the words of a panel, and back."""
import json

import pytest

np = pytest.importorskip("numpy")

from core.modules import raster_filter as subject
from core.modules.widget_types import NOTHING, condition_range, condition_values, make_range, make_values
from filtermate_core.domain.raster_filter_criteria import RasterDerivative, RasterSelection, RasterSelectionMode

pytestmark = pytest.mark.unit


def quote(name):
    return f'"{name}"'


def base(**more):
    return dict(id="r1", kind="range", layer_id="mnh", layer_name="Heights", field=subject.band_field(1), title="", **more)


@pytest.mark.parametrize("integer, low, high", [(False, 3.0, 8.25), (True, 3, 8), (False, -1.5e-07, 2.0), (False, 0.0, 1e+20)])
def test_what_a_range_writes_is_read_back_to_the_letter_also_from_a_project(integer, low, high):
    row = dict(make_range(base(), -10.0, 1e+21, integer=integer), low=low, high=high)
    asked = condition_range(row, quote, str)
    chosen = subject.selection(asked)
    assert (chosen.minimum, chosen.maximum) == (low, high)
    stored = RasterSelection.from_dict(json.loads(json.dumps(chosen.to_dict())))
    assert subject.conjuncts(subject.text(stored)) == subject.conjuncts(asked)


def test_one_bound_alone():
    chosen = subject.selection('"@2" >= 4.5')
    assert (chosen.band, chosen.minimum, chosen.maximum) == (2, 4.5, None)
    assert subject.text(chosen) == '"@2" >= 4.5'


def test_the_classes_kept_are_read_back():
    row = dict(make_values(dict(base(), kind="values"), [1, 2, 3]), chosen=[1, 3])
    asked = condition_values(row, quote, str)
    assert asked == '"@1" IN (1, 3)' and subject.text(subject.selection(asked)) == asked


def test_conditions_are_crossed_whatever_wrote_them():
    chosen = subject.selection('("@1" >= 0) AND ("@1" <= 10) AND ("@1" >= 3.5 AND "@1" <= 8)')
    assert (chosen.minimum, chosen.maximum) == (3.5, 8)
    assert subject.selection('"@1" IN (1, 2, 3, 7) AND "@1" IN (2, 3, 9) AND "@1" >= 3').classes == {3}


@pytest.mark.parametrize("asked", [NOTHING, '"@1" >= 8 AND "@1" <= 3', '"@1" IN (1) AND "@1" IN (2)',
                                   f'"@1" >= 3 AND {NOTHING}'])
def test_what_keeps_no_pixel_is_a_selection_of_nothing_not_of_everything(asked):
    chosen = subject.selection(asked)
    assert chosen.mode is RasterSelectionMode.CLASSES and not chosen.classes
    assert chosen.to_calc_formula("r") == "0" and subject.text(chosen) == NOTHING


@pytest.mark.parametrize("asked", ["", subject.OTHER, '"height" >= 3', '"@1" >= 3 AND "@2" <= 4', '"@0" >= 3',
                                   '"@1" >= 3 OR "@1" <= 1', '"@1" IN (1.5)', '"@1" >= (SELECT 1)',
                                   f'{subject.OTHER} AND "@1" >= 3'])
def test_a_text_that_is_not_of_a_panel_is_no_selection(asked):
    assert subject.selection(asked) is None


@pytest.mark.parametrize("chosen", [
    RasterSelection(minimum=1.0, seeds=((1, 2),)), RasterSelection(segments=("POLYGON((0 0, 1 0, 1 1, 0 0))",)),
    RasterSelection(minimum=5.0, derivative=RasterDerivative.SLOPE_DEGREES),
    RasterSelection(mode=RasterSelectionMode.EXPRESSION, expression='"r@1" > 2')])
def test_what_exploring_chose_another_way_is_said_as_something_else(chosen):
    assert subject.text(chosen) == subject.OTHER


def test_no_selection_is_no_filter():
    assert subject.text(None) == "" and subject.text(RasterSelection()) == ""


def test_the_band_of_a_widget():
    assert subject.band_of(subject.band_field(3)) == 3
    assert [subject.band_of(name) for name in ("height", "@0", "@", "@1x", None, 1)] == [0] * 6


def test_the_steps_hold_every_pixel_once_also_those_a_coarser_reading_did_not_see():
    values = np.sort(np.array([-1.0, 0.0, 0.5, 1.0, 1.5, 2.0, 9.0]))
    assert subject.bins(values, 0.0, 2.0, 2) == [3, 4]
    assert subject.bins(np.array([]), 0.0, 2.0, 2) == [0, 0] and subject.bins(values, 1.0, 1.0, 2) == [0, 0]


def test_the_steps_are_those_of_numpy_inside_the_bounds():
    values = np.sort(np.random.default_rng(1).uniform(0, 18, 5000))
    assert subject.bins(values, 0.0, 18.0, 24) == list(np.histogram(values, 24, (0.0, 18.0))[0])


def test_both_ends_are_kept():
    values = np.array([1.0, 2.0, 2.0, 3.0])
    assert [subject.within(values, *ends) for ends in ((2.0, 2.0), (None, 2.0), (2.0, None), (4.0, None), (3.0, 1.0))
            ] == [2, 3, 3, 0, 0]
    assert subject.classes(values, (2, 5)) == {2: 2, 5: 0}


@pytest.mark.parametrize("area, said", [
    (0.0, ("0.0", "m²")), (2.25, ("2.2", "m²")), (36.4, ("36", "m²")), (9232.0, ("9232", "m²")), (9999.7, ("1.0", "ha")),
    (55_000.0, ("5.5", "ha")), (12_400_000.0, ("12.4", "km²")), (None, ("", "")), (float("nan"), ("", ""))])
def test_an_area_is_short(area, said):
    assert subject.area_text(area) == said


@pytest.mark.parametrize("counts, drawn, over", [
    ([36_500, 0, 200, 2000, 400], [8000, 0, 200, 2000, 400], [0]),  # the ground under the roofs
    ([900, 800, 10, 5], [40, 40, 10, 5], [0, 1]),
    ([30, 20, 10], [30, 20, 10], []), ([5], [5], []), ([], [], []), ([0, 0], [0, 0], []),
    ([900, 900, 900, 900, 1], [900, 900, 900, 900, 1], [])])  # four tall ones: the raster is made of them
def test_a_bar_far_above_the_others_is_cut(counts, drawn, over):
    assert subject.cut(counts) == (drawn, over)
