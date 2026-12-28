# -*- coding: utf-8 -*-
"""The words that decide whether a measure of the agent is in metres (``adapters.public_api.measures``).

QGIS stays mocked: the headless bench ``tests/qgis_headless/check_agent_measures.py`` measures for real.
"""
import importlib
import pathlib
import sys
import types

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_measures_test"


def _load():
    for name, path in (("", _ROOT), (".adapters", _ROOT / "adapters"),
                       (".adapters.public_api", _ROOT / "adapters" / "public_api")):
        package = types.ModuleType(_PKG + name)
        package.__path__ = [str(path)]
        sys.modules[_PKG + name] = package
    return importlib.import_module(f"{_PKG}.adapters.public_api.measures")


measures = _load()


@pytest.mark.parametrize("text", ['"pop" > 10', "area($geometry) > 1", "$x > 1", "$areas", "length(\"name\") > 3", ""])
def test_an_expression_without_a_measure_of_the_ellipsoid_is_left_alone(text):
    assert measures.project_measure_problem(object(), text) == ""


@pytest.mark.parametrize("text", ["$area > 10000", "$length >= 5", "$perimeter / 2 > 3", "round($area / 10000, 2)"])
def test_the_measures_of_the_project_are_what_is_recognised(text):
    assert measures._measures_in(text)


@pytest.mark.parametrize("text", ["'$area'", "\"$length\" > 3", "'it''s $area' || \"n\"", "$areas", "area($geometry)"])
def test_a_measure_between_quotes_is_a_text_or_a_field(text):
    assert not measures._measures_in(text)
    assert measures.with_factors(text, FEET) == text


FEET = {"area": "0.09290304", "length": "0.3048", "perimeter": "0.3048"}


@pytest.mark.parametrize("text, kept", [
    ("$area >= 20000", "($area * 0.09290304) >= 20000"),
    ("$length / 1000", "($length * 0.3048) / 1000"),
    ("$area / $perimeter", "($area * 0.09290304) / ($perimeter * 0.3048)"),
    ("'$area: ' || round($area)", "'$area: ' || round(($area * 0.09290304))"),
    ("$AREA > 5", "($AREA * 0.09290304) > 5"),
])
def test_a_measure_kept_in_a_project_in_feet_is_put_in_metres(text, kept):
    assert measures.with_factors(text, FEET) == kept
    # read back from the style and sent again: not converted twice
    assert measures.with_factors(kept, FEET) == kept


@pytest.mark.parametrize("text", ["$area * 0.09290304 > 20000", "round($area*0.09290304, 1)",
                                  "($area * 0.09290304 / 10000)"])
def test_a_factor_written_another_way_is_not_applied_twice(text):
    assert measures.with_factors(text, FEET) == text


HECTARES = {"area": "10000", "length": "", "perimeter": ""}
KILOMETRES = {"area": "1000000", "length": "1000", "perimeter": "1000"}


@pytest.mark.parametrize("factors, text, kept", [
    # 27/12/2026: the factor read anywhere in the expression was taken for a conversion already made. A threshold in
    # metres that is worth the factor (one hectare, one kilometre, one square kilometre) was kept as it was, and
    # compared with a measure in the units of the project: false by the factor, without a word.
    (HECTARES, "$area > 10000", "($area * 10000) > 10000"),
    (HECTARES, "$area >= 10000 AND $area < 50000", "($area * 10000) >= 10000 AND ($area * 10000) < 50000"),
    (HECTARES, "round($area / 10000, 2) || ' ha'", "round(($area * 10000) / 10000, 2) || ' ha'"),
    (HECTARES, "$area > 5000", "($area * 10000) > 5000"),
    (KILOMETRES, "$length > 1000", "($length * 1000) > 1000"),
    (KILOMETRES, "$perimeter / 1000", "($perimeter * 1000) / 1000"),
    (KILOMETRES, "$area >= 1000000", "($area * 1000000) >= 1000000"),
    (KILOMETRES, "$area / 1000000 > 2 OR $length > 1000", "($area * 1000000) / 1000000 > 2 OR ($length * 1000) > 1000"),
])
def test_a_threshold_worth_the_factor_is_still_a_threshold_in_metres(factors, text, kept):
    assert measures.with_factors(text, factors) == kept
    # ... and what was kept, read back from the style and sent again, is not converted twice
    assert measures.with_factors(kept, factors) == kept


@pytest.mark.parametrize("factors, text", [
    (HECTARES, "$area * 10000 > 5000"), (HECTARES, "$area*10000.0 > 5000"), (HECTARES, "10000 * $area > 5000"),
    (HECTARES, "( $area ) * 1e4 > 5000"), (KILOMETRES, "round($length * 1000) || ' m'"),
])
def test_a_measure_multiplied_by_its_factor_is_already_in_metres(factors, text):
    assert measures.with_factors(text, factors) == text


ACRES = {"area": "4046.85642", "length": "", "perimeter": ""}
US_FEET = {"area": "", "length": "0.30480061", "perimeter": "0.30480061"}  # 1200 / 3937, in nine digits


@pytest.mark.parametrize("factors, text, kept", [
    # The measure divides: the factor multiplies the quotient, not the measure (a density, a slope). The first one is
    # the example of a formula the model is given, in a project in square kilometres.
    (KILOMETRES, '"pop" / $area * 1000000 > 50', '"pop" / ($area * 1000000) * 1000000 > 50'),
    (HECTARES, '"pop" / $area * 10000', '"pop" / ($area * 10000) * 10000'),
    (HECTARES, '("pop" / $area) * 10000', '("pop" / ($area * 10000)) * 10000'),
    (HECTARES, '"pop" / ($area) * 10000', '"pop" / (($area * 10000)) * 10000'),
    (KILOMETRES, 'round("dz" / $length * 1000, 1)', 'round("dz" / ($length * 1000) * 1000, 1)'),
    # ... or the number that multiplies it divides: a yield for each hectare, a cost for each kilometre
    (HECTARES, '"t_ha" / 10000 * $area', '"t_ha" / 10000 * ($area * 10000)'),
    (KILOMETRES, '"cost_km" / 1000 * $length', '"cost_km" / 1000 * ($length * 1000)'),
    (HECTARES, '"a" % 10000 * $area', '"a" % 10000 * ($area * 10000)'),
    # a number that only looks like the factor, a field named after it
    (HECTARES, "$area * 100000", "($area * 10000) * 100000"),
    (HECTARES, "$area * 10000.5", "($area * 10000) * 10000.5"),
    (HECTARES, "c10000 * $area", "c10000 * ($area * 10000)"),
    (HECTARES, '"c10000" * $area', '"c10000" * ($area * 10000)'),
    # what a function gives is not the measure: converted, see the known limit of with_factors
    (HECTARES, "round($area) * 10000", "round(($area * 10000)) * 10000"),
    (HECTARES, "(5 + $area) * 10000", "(5 + ($area * 10000)) * 10000"),
    (HECTARES, "10000 * ($area + 5)", "10000 * (($area * 10000) + 5)"),
])
def test_the_factor_beside_a_measure_it_does_not_multiply_says_nothing(factors, text, kept):
    assert measures.with_factors(text, factors) == kept
    assert measures.with_factors(kept, factors) == kept


@pytest.mark.parametrize("factors, text", [
    (HECTARES, '"pop" / ($area * 10000)'), (HECTARES, "10000 * ($area)"), (HECTARES, "10000 * ( ( $area ) )"),
    (HECTARES, "(($area)) * 10000"), (HECTARES, "2 * 10000 * $area"), (HECTARES, "$area * 10000 / \"pop\""),
    (HECTARES, '"name" IS NOT NULL AND ($area) * 10000 > 5'),
    (ACRES, "$area * 4046.8564224 > 5"), (US_FEET, "$length * 0.3048006096 > 5"),
])
def test_a_measure_in_brackets_of_its_own_or_with_a_longer_factor_is_already_in_metres(factors, text):
    assert measures.with_factors(text, factors) == text


def test_each_measure_is_read_on_its_own():
    assert measures.with_factors("($area * 10000) > 5000 AND $area < 10000", HECTARES) == (
        "($area * 10000) > 5000 AND ($area * 10000) < 10000")
    # the factor of the lengths beside an area says nothing of the area
    assert measures.with_factors("$area * 1000 > 5", KILOMETRES) == "($area * 1000000) * 1000 > 5"


def test_a_factor_between_quotes_is_only_a_text():
    assert measures.with_factors("'0.09290304' || $area", FEET) == "'0.09290304' || ($area * 0.09290304)"


def test_an_expression_the_layer_already_holds_is_left_as_it_is():
    held = "round($area / 43560, 2)"
    assert measures.kept_in_metres(object(), held, {held}) == held


def test_a_measure_with_no_factor_is_left_alone():
    metric = {"area": "", "length": "0.3048", "perimeter": "0.3048"}
    assert measures.with_factors("$area > 5 AND $length > 2", metric) == "$area > 5 AND ($length * 0.3048) > 2"


def test_web_mercator_is_not_in_metres_whatever_its_units():
    crs = types.SimpleNamespace(authid=lambda: "EPSG:3857", isValid=lambda: True, isGeographic=lambda: False)
    assert measures.is_web_mercator(crs) and measures.needs_metric_crs(crs)


def test_a_crs_in_degrees_needs_metres():
    crs = types.SimpleNamespace(authid=lambda: "EPSG:4326", isValid=lambda: True, isGeographic=lambda: True)
    assert measures.needs_metric_crs(crs) and not measures.is_web_mercator(crs)


def test_an_unknown_crs_is_left_as_it_is():
    assert not measures.needs_metric_crs(types.SimpleNamespace(isValid=lambda: False))
    assert not measures.needs_metric_crs(None)
