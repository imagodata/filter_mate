# -*- coding: utf-8 -*-
"""``search_imagery`` takes ``area`` and says which area it searched (2026-11-30).

The answer of the tool holds the box searched in its ``query``; with an ``area`` it also says what was taken (the words of
the work area: "the area given, read in degrees (EPSG:4326)") and, when a ``bbox`` was given too, that the box was ignored.

The module is loaded for real under a synthetic package; the catalog, the work area and the network are stand-ins.
"""
import importlib
import pathlib
import sys
import types
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_search_imagery_area_test"
WORDS = "the area given, read in degrees (EPSG:4326)"


def _load():
    for name, path in (("", _ROOT), (".core", _ROOT / "core"), (".core.agent", _ROOT / "core" / "agent"),
                       (".core.domain", _ROOT / "core" / "domain"), (".adapters", _ROOT / "adapters"),
                       (".adapters.agent", _ROOT / "adapters" / "agent"),
                       (".adapters.public_api", _ROOT / "adapters" / "public_api"),
                       (".adapters.qgis", _ROOT / "adapters" / "qgis")):
        package = types.ModuleType(_PKG + name)
        package.__path__ = [str(path)]
        sys.modules[_PKG + name] = package
    stubbed = "qgis.PyQt.QtNetwork" not in sys.modules
    if stubbed:
        sys.modules["qgis.PyQt.QtNetwork"] = MagicMock()
    try:
        return importlib.import_module(f"{_PKG}.adapters.public_api.project_control")
    finally:
        if stubbed:
            sys.modules.pop("qgis.PyQt.QtNetwork", None)


project_control = _load()


@pytest.fixture
def searched(monkeypatch):
    """The box the catalog was asked, and the area resolver of the work area: ``area`` is read as a box in degrees."""
    asked = []
    monkeypatch.setattr(project_control, "resolve_platform", lambda platform, extra: (project_control.KIND_STAC, "https://stac"))
    monkeypatch.setattr(project_control, "_json_answer",
                        lambda platform, url, body=None, accept="": asked.append(body) or {"features": []})
    module = types.ModuleType(f"{_PKG}.adapters.public_api.work_area")
    module.resolve = lambda area=None, **kwargs: SimpleNamespace(degrees=lambda: [5.89, 44.03, 5.99, 44.13], words=WORDS)
    module.footprint_relation = MagicMock(return_value="unknown")
    monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setattr(sys.modules[f"{_PKG}.adapters.public_api"], "work_area", module, raising=False)
    return asked


def test_an_area_is_the_box_searched_and_the_answer_says_which_area_was_taken(searched):
    answer = project_control.search_imagery(area="POLYGON((5.89 44.03, 5.99 44.03, 5.99 44.13, 5.89 44.13, 5.89 44.03))")
    assert "[5.89, 44.03, 5.99, 44.13]" in answer["query"] and f"area: {WORDS}" in answer["query"]
    assert "ignored" not in answer["query"]
    assert b"5.89" in searched[0]


def test_an_area_wins_over_a_bbox_and_the_answer_says_the_box_was_ignored(searched):
    answer = project_control.search_imagery(bbox=[1.0, 2.0, 3.0, 4.0], area="POLYGON((5.89 44.03, 5.99 44.13))")
    assert "bbox was ignored: area wins" in answer["query"]
    assert "[1.0, 2.0, 3.0, 4.0]" not in answer["query"]


def test_a_bbox_alone_is_searched_as_it_was(searched):
    answer = project_control.search_imagery(bbox=[1.0, 2.0, 3.0, 4.0])
    assert answer["query"].endswith("over [1.0, 2.0, 3.0, 4.0]")
