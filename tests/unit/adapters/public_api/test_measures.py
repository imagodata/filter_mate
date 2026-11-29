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
    assert measures._MEASURED.search(text)


def test_web_mercator_is_not_in_metres_whatever_its_units():
    crs = types.SimpleNamespace(authid=lambda: "EPSG:3857", isValid=lambda: True, isGeographic=lambda: False)
    assert measures.is_web_mercator(crs) and measures.needs_metric_crs(crs)


def test_a_crs_in_degrees_needs_metres():
    crs = types.SimpleNamespace(authid=lambda: "EPSG:4326", isValid=lambda: True, isGeographic=lambda: True)
    assert measures.needs_metric_crs(crs) and not measures.is_web_mercator(crs)


def test_an_unknown_crs_is_left_as_it_is():
    assert not measures.needs_metric_crs(types.SimpleNamespace(isValid=lambda: False))
    assert not measures.needs_metric_crs(None)
