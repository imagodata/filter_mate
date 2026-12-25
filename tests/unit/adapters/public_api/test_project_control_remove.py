# -*- coding: utf-8 -*-
"""remove_layers: one layer listed twice is one layer, even when another has its name (2026-12-25).

Same harness as test_project_control_crs.py: the module loads for real, QGIS is stand-ins.
"""
import sys

import pytest

from .test_project_control_crs import _load

pytestmark = pytest.mark.unit

project_control = _load()


class Layer:
    def __init__(self, layer_id, name):
        self.id, self.name = (lambda: layer_id), (lambda: name)


class Project:
    def __init__(self, *layers):
        self.layers = {layer.id(): layer for layer in layers}
        self.with_it = {}  # what goes with a layer: {id: id}

    def mapLayer(self, layer_id):
        return self.layers.get(layer_id)

    def removeMapLayer(self, layer_id):
        del self.layers[layer_id]
        self.layers.pop(self.with_it.get(layer_id), None)


@pytest.fixture
def project(monkeypatch):
    held = Project(Layer("p1", "Parcelles"), Layer("p2", "Parcelles"), Layer("r", "Relief"))
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsProject", type("P", (), {"instance": staticmethod(lambda: held)}),
                        raising=False)
    monkeypatch.setattr(project_control, "resolve_layer", lambda reference: held.mapLayer(reference) or next(
        (layer for layer in held.layers.values() if layer.name() == reference), None))
    monkeypatch.setattr(project_control, "_has_unsaved_edits", lambda layer: False)
    return held


@pytest.mark.parametrize("references", [["Parcelles", "Parcelles"], ["Parcelles", "p1"], ["p1", "Parcelles"]])
def test_a_layer_listed_twice_takes_no_other_with_it(project, references):
    assert project_control.remove_layers(references) == {"done": ["Parcelles"], "failed": {}}
    assert list(project.layers) == ["p2", "r"]


def test_two_layers_of_one_name_by_their_ids_both_go(project):
    assert project_control.remove_layers(["p1", "p2", "gone"]) == {
        "done": ["Parcelles", "Parcelles"], "failed": {"gone": "layer not found"}}
    assert list(project.layers) == ["r"]


def test_a_layer_gone_with_the_one_before_it_is_done(project):
    project.with_it = {"p1": "r"}
    assert project_control.remove_layers(["p1", "r"]) == {"done": ["Parcelles", "Relief"], "failed": {}}


def test_a_layer_with_unsaved_edits_stays(project, monkeypatch):
    monkeypatch.setattr(project_control, "_has_unsaved_edits", lambda layer: layer.id() == "p1")
    answer = project_control.remove_layers(["Parcelles", "Relief"])
    assert answer["done"] == ["Relief"] and "unsaved edits" in answer["failed"]["Parcelles"]
    assert list(project.layers) == ["p1", "p2"]
