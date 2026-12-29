# -*- coding: utf-8 -*-
"""A key proven unique is proven again once the data of its layer changed (adapters/qgis/key_verdicts.py).

2026-12-28: an "id" repeated by a feature copied and saved went on being the key of its layer until QGIS was closed.
"""
import importlib.util
import pathlib
import sys
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit
_QGIS = pathlib.Path(__file__).resolve().parents[4] / "adapters" / "qgis"


class Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def disconnect(self, slot):
        self.slots.remove(slot)

    def emit(self, *args):
        for slot in list(self.slots):
            slot(*args)


class Layer:
    def __init__(self, layer_id):
        self._id, self.subset = layer_id, ''
        self.afterCommitChanges, self.dataChanged, self.subsetStringChanged = Signal(), Signal(), Signal()

    def id(self):
        return self._id

    def subsetString(self):
        return self.subset

    def setSubsetString(self, subset):
        """As QGIS does: the provider says dataChanged, then the layer says that its filter changed."""
        self.subset = subset
        self.dataChanged.emit()
        self.subsetStringChanged.emit()


@pytest.fixture
def made(monkeypatch):
    forgotten = []
    package = "fm_key_verdicts_test"
    probe = SimpleNamespace(clear_capability_cache=lambda: forgotten.append('all'), forget_keys=lambda layer_id, saved=False:
                            forgotten.append(f"{layer_id} saved" if saved else layer_id))
    monkeypatch.setitem(sys.modules, package, SimpleNamespace(__path__=[str(_QGIS)]))
    monkeypatch.setitem(sys.modules, package + ".source_capability_probe", probe)
    spec = importlib.util.spec_from_file_location(package + ".key_verdicts", _QGIS / "key_verdicts.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    layers = {name: Layer(name) for name in "ab"}
    project = SimpleNamespace(layersAdded=Signal(), layersWillBeRemoved=Signal(), cleared=Signal(),
                              mapLayers=lambda: layers)
    monkeypatch.setattr(module, "QgsProject", SimpleNamespace(instance=lambda: project))
    monkeypatch.setattr(module, "QgsVectorLayer", Layer)
    return module.KeyVerdicts(), layers, project, forgotten


def test_the_edits_saved(made):
    _verdicts, layers, _project, forgotten = made
    layers["a"].afterCommitChanges.emit()
    assert forgotten == ["a saved"]


def test_the_data_changed_and_not_the_filter(made):
    _verdicts, layers, _project, forgotten = made
    for subset in ('"id" = 1', '"id" = 2', ''):
        layers["a"].setSubsetString(subset)
    assert forgotten == [], "a filter keeps the verdicts: they are those of the whole table"
    layers["a"].dataChanged.emit()
    assert forgotten == ["a"]


def test_a_layer_added_is_followed_once(made):
    _verdicts, layers, project, forgotten = made
    added = Layer("c")
    project.layersAdded.emit([added, layers["a"], object()])
    for layer in (added, layers["a"]):
        layer.afterCommitChanges.emit()
    assert forgotten == ["c saved", "a saved"]


def test_a_layer_removed_is_left(made):
    _verdicts, layers, project, forgotten = made
    project.layersWillBeRemoved.emit(["a"])
    assert forgotten == ["a"]
    layers["a"].dataChanged.emit()
    assert forgotten == ["a"] and not layers["a"].afterCommitChanges.slots


def test_another_project(made):
    _verdicts, _layers, project, forgotten = made
    project.cleared.emit()
    assert forgotten == ["all"]


def test_nothing_is_followed_after_the_teardown(made):
    verdicts, layers, project, forgotten = made
    verdicts.teardown()
    del forgotten[:]
    layers["a"].afterCommitChanges.emit()
    project.cleared.emit()
    project.layersAdded.emit([Layer("c")])
    assert forgotten == []
    assert not any(signal.slots for signal in (project.layersAdded, project.layersWillBeRemoved, project.cleared))
