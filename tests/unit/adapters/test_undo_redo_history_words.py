# -*- coding: utf-8 -*-
"""What a step of the dock is called in the history, in the language of the user (2026-12-18: « Filter: » and
« Unfilter » were read in English in the history of a French QGIS)."""
import types

import pytest

from . import test_undo_redo_cross_layer as cross
from .test_undo_redo_cross_layer import MRO_EXPR, _load

env = cross.env
pytestmark = pytest.mark.unit

FRENCH = {("UndoRedoHandler", "Filter: {0}"): "Filtrer : {0}",
          ("UndoRedoHandler", "Global filter: {0} layers"): "Filtre global : {0} couches",
          ("Modules", "Unfilter"): "Défiltrer"}


@pytest.fixture
def french(env, monkeypatch):
    handler, history, layers, _applied = env
    monkeypatch.setattr(_load(), "QCoreApplication", types.SimpleNamespace(
        translate=lambda context, text: FRENCH.get((context, text), text)))
    return handler, history, layers


def push(handler, layer, targets=(), label=None):
    task = {"layers": [{"layer_id": name, "layer_provider_type": "ogr"} for name in targets]}
    if label:
        task["history_label"] = label
    parameters = {"infos": {"layer_provider_type": "ogr"}, "task": task}
    handler.initialize_filter_history(layer, task["layers"], parameters)
    handler.push_filter_to_history(layer, parameters, 5, "ogr", 1 + len(targets))


def test_a_filter_of_one_layer_is_named_by_its_expression(french):
    handler, history, layers = french
    layers["pop"].subsetString.return_value = '"code" = 1'
    push(handler, layers["pop"])
    step = history.peek_undo()
    assert step.description == 'Filtrer : "code" = 1' and dict(step.metadata)["operation"] == "filter"


def test_a_long_expression_is_cut(french):
    handler, history, layers = french
    layers["pop"].subsetString.return_value = '"code" IN (' + ", ".join(str(number) for number in range(40)) + ")"
    push(handler, layers["pop"])
    said = history.peek_undo().description
    assert said.startswith('Filtrer : "code" IN (0, 1') and said.endswith("...")
    assert len(said) == len("Filtrer : ") + 60 + 3


def test_a_filter_of_several_layers_says_how_many(french):
    handler, history, layers = french
    layers["mro"].subsetString.return_value = MRO_EXPR + " AND 1 = 1"
    layers["pop"].subsetString.return_value = "x = 2"
    push(handler, layers["mro"], targets=("pop",))
    assert history.peek_undo().description == "Filtre global : 2 couches"


@pytest.mark.parametrize("targets", [(), ("pop",)])
def test_an_unfilter_is_named_by_the_word_of_its_button_and_stays_an_unfilter(french, targets):
    handler, history, layers = french
    for name in ("mro", *targets):
        layers[name].subsetString.return_value = ""
    push(handler, layers["mro"], targets=targets, label="Unfilter")
    step = history.peek_undo()
    assert step.description == "Défiltrer" and dict(step.metadata)["operation"] == "unfilter"


def test_a_step_given_its_own_name_keeps_it(french):
    handler, history, layers = french
    layers["pop"].subsetString.return_value = "x = 2"
    push(handler, layers["pop"], label="My step")
    step = history.peek_undo()
    assert step.description == "My step" and dict(step.metadata)["operation"] == "filter"
