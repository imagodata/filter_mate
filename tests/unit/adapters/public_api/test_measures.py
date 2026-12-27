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
