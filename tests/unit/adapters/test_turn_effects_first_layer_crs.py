# -*- coding: utf-8 -*-
"""The CRS QGIS gives an empty project with the first layer a call of the agent adds is undone with that layer
(2026-11-29: a basemap added before a zoom on a map without any layer left the project in Web Mercator once undone).

``turn_effects`` is loaded by path under a private package: ``core`` is the real one, QGIS and the project are
stand-ins.
"""
import importlib.util
import pathlib
import sys
import types

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_PKG = "fm_turn_effects_first_layer_crs_test"


class Crs:
    def __init__(self, authid):
        self._authid = authid

    def authid(self):
        return self._authid


class Layer:
    def __init__(self, layer_id):
        self._id = layer_id

    def id(self):
        return self._id

    def name(self):
        return self._id

    def providerType(self):
        return "memory"  # no layer definition to export here


class Project:
    def __init__(self):
        self.layers, self.crs_now = {}, Crs("EPSG:4326")

    def mapLayers(self):
        return dict(self.layers)

    def mapLayer(self, layer_id):
        return self.layers.get(layer_id)

    def crs(self):
        return self.crs_now

    def relationManager(self):
        return types.SimpleNamespace(relations=lambda: {})

    def add(self, layer_id, crs=None):
        """A layer comes; the first one gives the project its CRS, as QGIS does."""
        if not self.layers and crs:
            self.crs_now = Crs(crs)
        self.layers[layer_id] = Layer(layer_id)


def _module(monkeypatch, name, path=None, **attrs):
    module = types.ModuleType(f"{_PKG}{name}")
    module.__path__ = [str(path)] if path else []
    for key, value in attrs.items():
        setattr(module, key, value)
    monkeypatch.setitem(sys.modules, module.__name__, module)
    return module


@pytest.fixture
def recorder(monkeypatch):
    project = Project()
    monkeypatch.setitem(sys.modules, "qgis.PyQt.QtXml", types.SimpleNamespace(QDomDocument=object))
    _module(monkeypatch, "")
    _module(monkeypatch, ".core", _ROOT / "core")
    for name in (".adapters", ".adapters.agent", ".adapters.public_api"):
        _module(monkeypatch, name)
    _module(monkeypatch, ".adapters.public_api.project_control", crs_definition=lambda crs: crs.authid(),
            map_has_layer=lambda: bool(project.layers))
    spec = importlib.util.spec_from_file_location(f"{_PKG}.adapters.agent.turn_effects",
                                                  _ROOT / "adapters" / "agent" / "turn_effects.py")
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "QgsProject", types.SimpleNamespace(instance=lambda: project))
    monkeypatch.setattr(module, "_place", lambda project, layer_id: ((), 0))
    monkeypatch.setattr(module, "_widgets_text", lambda project: "[]")  # read, or the call is refused
    return types.SimpleNamespace(new=lambda: module.EffectsRecorder(settings=False), project=project)


def _call(name):
    return types.SimpleNamespace(name=name, arguments={})


def test_a_call_that_brings_the_first_layer_undoes_the_crs_it_gave_the_project(recorder):
    effects = recorder.new()
    effects.before_call(_call("zoom_to"))
    recorder.project.add("osm", "EPSG:3857")  # the basemap a zoom on an empty map added
    effects.after_call()
    assert effects.finish() == (("added", "osm", "", ((), 0), "osm"), ("project_crs", "", "EPSG:4326", "EPSG:3857"))


def test_the_crs_changed_a_moment_after_the_call_is_still_the_turns(recorder):
    """QGIS gives the CRS a turn of the event loop after the layer came: after the call of add_basemap ended."""
    effects = recorder.new()
    effects.before_call(_call("add_basemap"))
    recorder.project.layers["osm"] = Layer("osm")
    effects.after_call()
    recorder.project.crs_now = Crs("EPSG:3857")
    assert ("project_crs", "", "EPSG:4326", "EPSG:3857") in effects.finish()


def test_a_first_layer_the_user_loads_between_calls_is_theirs_with_its_crs(recorder):
    effects = recorder.new()
    effects.before_call(_call("find_place"))
    effects.after_call()
    recorder.project.add("theirs", "EPSG:2154")  # while the model thinks
    assert effects.finish() == ()


def test_a_project_with_a_layer_keeps_the_crs_out_of_the_turn(recorder):
    recorder.project.add("roads", "EPSG:2154")
    effects = recorder.new()
    effects.before_call(_call("add_basemap"))
    recorder.project.add("osm")
    recorder.project.crs_now = Crs("EPSG:3857")  # the user changed it meanwhile
    effects.after_call()
    assert [effect[0] for effect in effects.finish()] == ["added"]
