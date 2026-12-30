# -*- coding: utf-8 -*-
"""The count asked before a copy of a service (``adapters.public_api.stream_copy._count_before_copying``).

Audit of 2026-11-30 (T16): a copy that asks the server for what the filter of the layer keeps (``server_filter``) was
counted over the whole area: an area of a million features filtered down to a thousand was refused as too many. The
count follows the copy (fixed with the copy in pieces, b1f2ea020); this test keeps it so.

The module is loaded for real under a synthetic package; the service is a stand-in.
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
_PKG = "fm_stream_copy_count_test"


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
        return importlib.import_module(f"{_PKG}.adapters.public_api.stream_copy")
    finally:
        if stubbed:
            sys.modules.pop("qgis.PyQt.QtNetwork", None)


copy_tool = _load()


@pytest.fixture
def server(monkeypatch):
    """A million features in the area, a thousand of them kept by the filter of the layer."""
    asked = []

    def count(layer, rect, filtered=True):
        asked.append(filtered)
        return SimpleNamespace(count=1_000 if filtered else 1_000_000, reason="")
    module = types.ModuleType(f"{_PKG}.adapters.qgis.service_area")
    module.count = count
    monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setattr(sys.modules[f"{_PKG}.adapters.qgis"], "service_area", module, raising=False)
    return asked


def _plan(server_filter):
    return SimpleNamespace(kind="features", area="rect", server_filter=server_filter, pieces_total=None,
                           limits=SimpleNamespace(auto_features=5_000, chat_max_features=100_000))


def test_a_copy_of_what_the_filter_keeps_is_counted_under_the_filter(server):
    plan = _plan(server_filter=True)
    copy_tool._count_before_copying(SimpleNamespace(name=lambda: "buildings"), plan)
    assert server == [True] and plan.pieces_total == 0  # one read


def test_a_copy_of_the_whole_area_is_counted_over_the_whole_area(server):
    with pytest.raises(ValueError):
        copy_tool._count_before_copying(SimpleNamespace(name=lambda: "buildings"), _plan(server_filter=False))
    assert server == [False]


def test_a_copy_canceled_says_so_in_english_in_every_language():
    """2026-12-30: project_control reads « canceled » to give the add up; in French the add went on after Stop."""
    def ended(stopped, error):
        return SimpleNamespace(stopped=stopped, result=SimpleNamespace(error=error))
    assert [copy_tool._why_not_copied(one) for one in (
        ended(True, "la copie a été annulée"), ended(False, "le service n'a pas pu être ouvert"), None)] == [
        "canceled", "le service n'a pas pu être ouvert", "FilterMate stopped during the copy"]
