# -*- coding: utf-8 -*-
"""The filter set at the add of a WFS layer (``project_control._filter_service_layer``), 2026-11-30.

A real take: ``add_service_layer`` with a ``filter`` was refused "Filtre serveur annulé ou délai dépassé" after the 60 s
the server is given. The filter was validated over the whole service (the Géoplateforme holds 94 million parcels) before the
layer was cut to the work area, which the same request answers in 2 to 5 s. It is now asked with the cut, and a delay
spent is asked once more before the add is refused.

The module is loaded for real under a synthetic package; the server, QGIS and the layer are stand-ins.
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
_PKG = "fm_project_control_add_filter_test"
FILTER = '"contenance" >= 10000'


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


class _Server:
    """What ``safe_set_subset_string`` and the memory of the failures say: ``answers`` one per request, in order."""

    def __init__(self, answers):
        self.answers = list(answers)  # "ok", "timeout" or "refused"
        self.asked = []
        self.timed_out = False
        self.error = ""

    def set_subset(self, layer, expression):
        self.asked.append(expression)
        answer = self.answers.pop(0) if self.answers else "ok"
        self.timed_out = answer == "timeout"
        self.error = {"ok": "", "timeout": "Server filter canceled or timed out.",
                      "refused": "the server rejected it"}[answer]
        return answer == "ok"


@pytest.fixture
def server(monkeypatch):
    holder = {}

    def install(answers):
        holder["server"] = _Server(answers)
        return holder["server"]

    def stub(name, **attributes):
        module = types.ModuleType(f"{_PKG}.{name}")
        module.__dict__.update(attributes)
        monkeypatch.setitem(sys.modules, module.__name__, module)
        package, _dot, leaf = module.__name__.rpartition(".")
        if package in sys.modules:
            monkeypatch.setattr(sys.modules[package], leaf, module, raising=False)

    for name in ("infrastructure", "infrastructure.database"):
        package = types.ModuleType(f"{_PKG}.{name}")
        package.__path__ = [str(_ROOT / "infrastructure")]
        monkeypatch.setitem(sys.modules, package.__name__, package)
    stub("infrastructure.database.sql_utils",
         safe_set_subset_string=lambda layer, expression: holder["server"].set_subset(layer, expression))
    stub("adapters.qgis.server_filter_translation",
         last_server_filter_timed_out=lambda layer: holder["server"].timed_out,
         last_server_filter_error=lambda layer: holder["server"].error)
    return install


def _layer():
    return SimpleNamespace(crs=lambda: SimpleNamespace(authid=lambda: "EPSG:4326"))


def _zone():
    rect = SimpleNamespace(xMinimum=lambda: 5.892664, yMinimum=lambda: 44.038867, xMaximum=lambda: 5.992664,
                           yMaximum=lambda: 44.138867)
    return SimpleNamespace(rect_in=lambda crs: rect)


def _unreadable_zone():
    def rect_in(crs):
        raise ValueError("no crs")
    return SimpleNamespace(rect_in=rect_in)


def test_the_cut_by_extent_is_written_the_way_the_cut_of_the_layer_is():
    cut = project_control._zone_cut(_layer(), _zone())
    assert cut.startswith("intersects_bbox($geometry, geom_from_wkt('POLYGON((5.892664 44.038867, 5.992664 44.038867,")
    assert project_control._zone_cut(_layer(), None) == ""
    assert project_control._zone_cut(_layer(), _unreadable_zone()) == ""


def test_the_filter_is_validated_over_the_area_with_its_cut(server):
    answered = server(["ok"])
    cut = project_control._zone_cut(_layer(), _zone())
    project_control._filter_service_layer(_layer(), FILTER, cut)
    assert answered.asked == [f"({FILTER}) AND {cut}"]


def test_without_a_zone_the_filter_is_asked_as_it_was(server):
    answered = server(["ok"])
    project_control._filter_service_layer(_layer(), FILTER)
    assert answered.asked == [FILTER]


def test_a_delay_spent_is_asked_a_second_time(server):
    answered = server(["timeout", "ok"])
    cut = project_control._zone_cut(_layer(), _zone())
    project_control._filter_service_layer(_layer(), FILTER, cut)  # does not raise
    assert answered.asked == [f"({FILTER}) AND {cut}"] * 2


def test_a_delay_spent_twice_refuses_the_add_and_says_why(server):
    answered = server(["timeout", "timeout"])
    cut = project_control._zone_cut(_layer(), _zone())
    with pytest.raises(ValueError) as refused:
        project_control._filter_service_layer(_layer(), FILTER, cut)
    assert "the layer was not added" in str(refused.value) and "timed out" in str(refused.value)
    assert len(answered.asked) == 2  # not a third, nor without the cut (slower)


def test_a_cut_the_server_refuses_leaves_the_filter_asked_alone(server):
    answered = server(["refused", "ok"])
    cut = project_control._zone_cut(_layer(), _zone())
    project_control._filter_service_layer(_layer(), FILTER, cut)
    assert answered.asked == [f"({FILTER}) AND {cut}", FILTER]


def test_a_filter_the_server_refuses_is_not_added(server):
    answered = server(["refused", "refused"])
    cut = project_control._zone_cut(_layer(), _zone())
    with pytest.raises(ValueError) as refused:
        project_control._filter_service_layer(_layer(), FILTER, cut)
    assert "the server rejected it" in str(refused.value)
    assert answered.asked == [f"({FILTER}) AND {cut}", FILTER]


def test_a_filter_that_is_not_plain_is_refused_before_any_request(server):
    answered = server(["ok"])
    with pytest.raises(ValueError):
        project_control._filter_service_layer(_layer(), "1=1; DROP TABLE x", "")
    assert answered.asked == []
