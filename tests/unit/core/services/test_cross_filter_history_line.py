# -*- coding: utf-8 -*-
"""The line a cross filter leaves in the history of the project: in the words the agent has for the same step, not
« cross filter from Relief » (2026-12-25)."""
import sys
import types

import pytest

from core.services import cross_filter_service as service_module
from filtermate_core.domain.cross_filter import CrossFilterRequest, TargetSpec
from filtermate_core.domain.filter_state import LayerSnapshot
from filtermate_core.domain.layer_kind import LayerKind

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def translated(monkeypatch):
    """What was asked of the translations of AgentChat: every line is one of its texts."""
    asked = []

    def translate(context, text):
        asked.append((context, text))
        return text
    monkeypatch.setattr(sys.modules["qgis.PyQt.QtCore"], "QCoreApplication", types.SimpleNamespace(translate=translate),
                        raising=False)
    return asked


def _line(names, source, request, changed):
    """The description recorded for a cross filter from ``source`` that changed the layers ``changed``."""
    project = types.SimpleNamespace(mapLayer=lambda layer_id: types.SimpleNamespace(
        name=lambda: names[layer_id]) if layer_id in names else None)
    changes = [(LayerSnapshot(layer_id, "vector"), LayerSnapshot(layer_id, "vector", subset="x")) for layer_id in changed]
    service = service_module.CrossFilterService()
    service._record(types.SimpleNamespace(changes=changes, project=project,
                                          source_job=types.SimpleNamespace(layer_name=source)), request)
    [operation] = service.history.undo_stack(request.source_layer_id)
    assert len(operation.changes) == len(changed)
    return operation.description


def _request(kind, source, *targets):
    return CrossFilterRequest(source, LayerKind(kind), targets=tuple(TargetSpec(t, LayerKind.VECTOR) for t in targets))


def test_the_layers_and_what_filters_them(translated):
    line = _line({"p": "Parcelles ≥ 1 ha"}, "Relief", _request("raster", "r", "p"), ["p"])
    assert line == "Filter on Parcelles ≥ 1 ha by Relief" and translated == [("AgentChat", "Filter on {} by {}")]


def test_only_the_layers_it_changed_and_three_at_most():
    names = {f"t{n}": f"Layer {n}" for n in range(6)}
    line = _line(names, "Relief", _request("raster", "r", *names), ["t1", "t2", "t3", "t4"])
    assert line == "Filter on Layer 1, Layer 2, Layer 3, … by Relief"


def test_the_source_is_not_one_of_the_layers_it_filters():
    names = {"r": "Relief", "p": "Parcelles"}
    assert _line(names, "Relief", _request("raster", "r", "p"), ["r", "p"]) == "Filter on Parcelles by Relief"
    assert _line(names, "Relief", _request("raster", "r", "p"), ["r"]) == "Filter on Relief"


def test_a_geometry_is_an_area_never_the_layer_it_was_read_in():
    """Its job is anchored on the first target: « Filter on A, B by A » would be false."""
    line = _line({"a": "A", "b": "B"}, "A", _request("other", "a", "a", "b"), ["a", "b"])
    assert line == "Filter on A, B by an area"


def test_a_layer_that_went_meanwhile_does_not_lose_the_operation():
    assert _line({}, "Relief", _request("raster", "r", "gone"), ["gone"]) == "Filter on Relief"

    class Broken:
        def mapLayer(self, _layer_id):
            raise RuntimeError("deleted")
    service = service_module.CrossFilterService()
    before = LayerSnapshot("p", "vector")
    service._record(types.SimpleNamespace(changes=[(before, before)], project=Broken(),
                                          source_job=types.SimpleNamespace(layer_name="Relief")),
                    _request("raster", "r", "p"))
    assert len(service.history.undo_stack("r")) == 1
