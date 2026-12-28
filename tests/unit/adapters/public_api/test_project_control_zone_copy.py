# -*- coding: utf-8 -*-
"""The copy of a layer of a service added over an area (``project_control._cut_to_zone``).

Audit of 2026-11-30 (T14): when the server did not take the area as a filter, the area was handed to ``local_copy`` as
a WKT with the authid of the CRS of the layer. A layer in a CRS of its own has none (``authid()`` is ""): ``local_copy``
then read the numbers in the CRS of the map, and copied another place.

The module is loaded for real under a synthetic package; the service, the copy and QGIS are stand-ins.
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
_PKG = "fm_project_control_zone_copy_test"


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


class _Crs:
    def __init__(self, authid):
        self._authid = authid

    def authid(self):
        return self._authid


@pytest.fixture
def copies(monkeypatch):
    """A server that counts 10 features and does not take the area as a filter; the copies asked are noted."""
    asked = []

    def local_copy(layer_id, **options):
        asked.append(options)
        return {"feature_count": 10}
    for name, attributes in (
            ("adapters.qgis.service_area", {"count": lambda layer, rect: SimpleNamespace(count=10, reason="")}),
            ("adapters.qgis.stream_copy", {"copy_limits": lambda: SimpleNamespace(auto_features=1000,
                                                                                  max_features=200_000)}),
            ("adapters.public_api.stream_copy", {"local_copy": local_copy})):
        module = types.ModuleType(f"{_PKG}.{name}")
        module.__dict__.update(attributes)
        monkeypatch.setitem(sys.modules, module.__name__, module)
        package, _dot, leaf = module.__name__.rpartition(".")
        monkeypatch.setattr(sys.modules[package], leaf, module, raising=False)
    monkeypatch.setattr(project_control, "_cut_layer_to_rect", lambda layer, rect: False)
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsGeometry",
                        SimpleNamespace(fromRect=lambda rect: SimpleNamespace(asWkt=lambda: "WKT rect in the layer CRS")),
                        raising=False)
    return asked


def _layer(authid):
    return SimpleNamespace(id=lambda: "wfs_1", name=lambda: "parcels", crs=lambda: _Crs(authid), subsetString=lambda: "")


def _zone(authid):
    rect = SimpleNamespace(xMinimum=lambda: 1, yMinimum=lambda: 2, xMaximum=lambda: 3, yMaximum=lambda: 4)
    return SimpleNamespace(words="the area given", crs=_Crs(authid), rect_in=lambda crs: rect,
                           wkt=lambda: "WKT of the area in its own CRS")


def test_a_layer_known_by_an_authid_is_copied_over_the_rectangle_in_its_crs(copies):
    found = project_control._cut_to_zone(_layer("EPSG:2154"), _zone("EPSG:4326"))
    assert copies[0]["extent_wkt"] == "WKT rect in the layer CRS" and copies[0]["crs"] == "EPSG:2154"
    assert found["vector_observation"]["count_scope"] == {"crs": "EPSG:2154", "bbox": [1, 2, 3, 4]}


def test_a_layer_in_a_crs_of_its_own_is_copied_over_the_area_in_the_crs_it_was_given_in(copies):
    found = project_control._cut_to_zone(_layer(""), _zone("EPSG:4326"))
    assert copies[0]["extent_wkt"] == "WKT of the area in its own CRS" and copies[0]["crs"] == "EPSG:4326"
    assert found["mode"] == "copy"


def test_with_no_authid_on_either_side_no_copy_is_made(copies):
    found = project_control._cut_to_zone(_layer(""), _zone(""))
    assert copies == [] and found["mode"] == "stream"
    assert "no CRS known by an identifier" in found["zone_note"]


@pytest.mark.parametrize("stopped, said", [
    ("count", "'parcels' was not added: canceled while the server counted its features"),
    ("copy", "'parcels' was not added: canceled")])
def test_an_add_that_is_stopped_says_so_though_its_layer_is_deleted(copies, monkeypatch, stopped, said):
    """The project deletes the layer it removes: its name read after that is a RuntimeError of the bindings."""
    alive = [True]

    def name():
        if not alive:
            raise RuntimeError("wrapped C/C++ object of type QgsVectorLayer has been deleted")
        return "parcels"

    def refused(layer_id, **options):
        raise ValueError("the copy was canceled")
    if stopped == "count":
        monkeypatch.setattr(sys.modules[f"{_PKG}.adapters.qgis.service_area"], "count",
                            lambda layer, rect: SimpleNamespace(count=None, reason="canceled"))
    else:
        monkeypatch.setattr(sys.modules[f"{_PKG}.adapters.public_api.stream_copy"], "local_copy", refused)
    project = SimpleNamespace(removeMapLayer=lambda layer_id: alive.clear())
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsProject", SimpleNamespace(instance=lambda: project), raising=False)
    layer = _layer("EPSG:2154")
    layer.name = name
    with pytest.raises(ValueError) as error:
        project_control._cut_to_zone(layer, _zone("EPSG:4326"))
    assert str(error.value) == said and not alive


# --- 2026-12-28: an error quoted in an answer that succeeds keeps the key of its address at home ---------------------

_QUOTED = "refused by https://h/ows?token=ZZsecret9ZZ"


def test_an_area_that_cannot_be_drawn_says_why_without_the_key(copies):
    def refused(crs):
        raise ValueError(_QUOTED)
    zone = _zone("EPSG:4326")
    zone.rect_in = refused
    found = project_control._cut_to_zone(_layer("EPSG:2154"), zone)
    assert "token=***" in found["zone_note"] and "ZZsecret9ZZ" not in str(found)


def test_a_copy_that_fails_says_why_without_the_key(copies, monkeypatch):
    def refused(layer_id, **options):
        raise ValueError(_QUOTED)
    monkeypatch.setattr(sys.modules[f"{_PKG}.adapters.public_api.stream_copy"], "local_copy", refused)
    found = project_control._cut_to_zone(_layer("EPSG:2154"), _zone("EPSG:4326"))
    assert "token=***" in str(found) and "ZZsecret9ZZ" not in str(found)


def test_a_file_that_cannot_be_checked_says_why_without_the_key(monkeypatch):
    stubbed = "qgis.PyQt.QtNetwork" not in sys.modules
    if stubbed:
        sys.modules["qgis.PyQt.QtNetwork"] = MagicMock()
    try:
        availability = importlib.import_module(f"{_PKG}.adapters.public_api.file_availability")
    finally:
        if stubbed:
            sys.modules.pop("qgis.PyQt.QtNetwork", None)

    def refused(url, headers, timeout_ms):
        raise ValueError(_QUOTED)
    monkeypatch.setattr(project_control, "_probe", refused)
    found = availability._read_url("https://h/a.gpkg", None)
    assert found == {"status": "unverified", "note": "refused by https://h/ows?token=***"}
