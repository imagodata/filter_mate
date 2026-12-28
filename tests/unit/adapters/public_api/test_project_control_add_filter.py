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

    MESSAGES = {"ok": "", "timeout": "Server filter canceled or timed out.", "unreached": "The server rejected the filter or "
                "could not be reached.", "refused": "the server rejected it", "stop": "Server filter canceled or timed out."}

    def __init__(self, answers):
        self.answers = list(answers)  # "ok", "timeout", "unreached", "refused" or "stop" (Stop pressed during the wait)
        self.asked = []
        self.kind = ""
        self.error = ""

    def set_subset(self, layer, expression):
        self.asked.append(expression)
        answer = self.answers.pop(0) if self.answers else "ok"
        self.kind = answer if answer in ("timeout", "unreached") else ""
        self.error = self.MESSAGES[answer]
        if answer == "stop":
            sys.modules[f"{_PKG}.adapters.agent.bounded_http"].abort_active()  # the user presses Stop during the wait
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
         last_server_filter_kind=lambda layer: holder["server"].kind,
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


def test_the_filter_a_layer_had_is_ended_before_its_cut(server, monkeypatch):
    """2026-12-28: the comment that ends it took the closing parenthesis, and the cut with it."""
    monkeypatch.setitem(sys.modules, f"{_PKG}.adapters.qgis.work_area_cut", SimpleNamespace(remember_cut=lambda *args: None))
    answered = server(["ok"])
    layer = SimpleNamespace(subsetString=lambda: f"{FILTER} -- one hectare", name=lambda: "parcels", id=lambda: "wfs_1")
    rect = SimpleNamespace(xMinimum=lambda: 0, yMinimum=lambda: 0, xMaximum=lambda: 100, yMaximum=lambda: 50)
    assert project_control._cut_layer_to_rect(layer, rect) is True
    [asked] = answered.asked
    assert asked.startswith(f"({FILTER} -- one hectare\n) AND intersects_bbox(")


def test_without_a_zone_the_filter_is_asked_as_it_was(server):
    answered = server(["ok"])
    project_control._filter_service_layer(_layer(), FILTER)
    assert answered.asked == [FILTER]


def test_a_delay_spent_is_asked_a_second_time(server):
    answered = server(["timeout", "ok"])
    cut = project_control._zone_cut(_layer(), _zone())
    project_control._filter_service_layer(_layer(), FILTER, cut)  # does not raise
    assert answered.asked == [f"({FILTER}) AND {cut}"] * 2


def test_a_delay_spent_twice_refuses_the_add_and_says_a_slow_service_may_be_the_cause(server):
    answered = server(["timeout", "timeout"])
    cut = project_control._zone_cut(_layer(), _zone())
    with pytest.raises(ValueError) as refused:
        project_control._filter_service_layer(_layer(), FILTER, cut)
    assert "the layer was not added" in str(refused.value) and "timed out" in str(refused.value)
    assert "too slow" in str(refused.value) and "local_copy" in str(refused.value)
    assert len(answered.asked) == 2  # never a third, nor without the cut (slower)


def test_a_cut_the_server_refuses_leaves_the_filter_asked_alone(server):
    answered = server(["refused", "ok"])
    cut = project_control._zone_cut(_layer(), _zone())
    project_control._filter_service_layer(_layer(), FILTER, cut)
    assert answered.asked == [f"({FILTER}) AND {cut}", FILTER]


def test_a_filter_the_server_refuses_is_not_added_after_two_requests_at_most(server):
    answered = server(["refused", "refused", "ok"])
    cut = project_control._zone_cut(_layer(), _zone())
    with pytest.raises(ValueError) as refused:
        project_control._filter_service_layer(_layer(), FILTER, cut)
    assert "the server rejected it" in str(refused.value) and "double quotes" in str(refused.value)
    assert answered.asked == [f"({FILTER}) AND {cut}", FILTER]


def test_a_delay_then_a_refusal_never_says_the_cut_was_refused(server):
    """Two requests at most: the delay asks the same one again; the refusal that follows ends there."""
    answered = server(["timeout", "refused", "ok"])
    cut = project_control._zone_cut(_layer(), _zone())
    with pytest.raises(ValueError) as refused:
        project_control._filter_service_layer(_layer(), FILTER, cut)
    assert answered.asked == [f"({FILTER}) AND {cut}"] * 2
    assert "cut" not in str(refused.value).lower()


def test_a_server_that_cannot_be_reached_says_a_slow_service_may_be_the_cause(server):
    """The network of QGIS gives up at the same 60 s as the filter, and no timeout is recognised: the message says so."""
    answered = server(["unreached", "refused"])
    cut = project_control._zone_cut(_layer(), _zone())
    with pytest.raises(ValueError) as refused:
        project_control._filter_service_layer(_layer(), FILTER, cut)
    assert "too slow" in str(refused.value) or "double quotes" in str(refused.value)
    assert len(answered.asked) == 2


def test_an_unreached_server_alone_says_a_slow_service_may_be_the_cause(server):
    server(["unreached"])
    with pytest.raises(ValueError) as refused:
        project_control._filter_service_layer(_layer(), FILTER)  # no cut: one request, nothing else to try
    assert "too slow" in str(refused.value) and "smaller area" in str(refused.value)


def test_stop_ends_the_wait_and_nothing_is_asked_after_it(server):
    answered = server(["stop", "ok"])
    cut = project_control._zone_cut(_layer(), _zone())
    with pytest.raises(ValueError) as refused:
        project_control._filter_service_layer(_layer(), FILTER, cut)
    assert "stopped by the user" in str(refused.value) and "too slow" not in str(refused.value)
    assert len(answered.asked) == 1  # not again, with the cut or without it


def test_stop_is_never_asked_again_even_when_the_first_request_was_a_delay(server):
    answered = server(["stop", "ok"])
    with pytest.raises(ValueError):
        project_control._filter_service_layer(_layer(), FILTER)
    assert len(answered.asked) == 1


def test_the_stop_of_the_agent_is_forgotten_once_the_filter_was_asked(server):
    bounded_http = sys.modules[f"{_PKG}.adapters.agent.bounded_http"]
    before = list(bounded_http._ACTIVE)
    server(["ok"])
    project_control._filter_service_layer(_layer(), FILTER)
    assert list(bounded_http._ACTIVE) == before


def test_a_filter_that_is_not_plain_is_refused_before_any_request(server):
    answered = server(["ok"])
    with pytest.raises(ValueError):
        project_control._filter_service_layer(_layer(), "1=1; DROP TABLE x", "")
    assert answered.asked == []
