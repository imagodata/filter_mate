# -*- coding: utf-8 -*-
"""The class counts of the Layers panel follow the filters set (adapters/qgis/legend_counts.py).

18/12/2026, La Valette: « Monuments et mémoriaux [81] » under « Tourisme et monuments [40] », the count before Filter.
"""
import importlib.util
import pathlib
import sys
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit
_PATH = pathlib.Path(__file__).resolve().parents[4] / "adapters" / "qgis" / "legend_counts.py"
_SPEC = importlib.util.spec_from_file_location("fm_legend_counts_test", _PATH)
lc = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = lc
_SPEC.loader.exec_module(lc)


@pytest.mark.parametrize("value, shown", [
    (1, True), (0, False), ("1", True), ("0", False), ("true", True), ("false", False), (True, True), (False, False),
    (None, False), ("", False),
])
def test_a_node_shows_its_counts(value, shown):
    node = MagicMock()
    node.customProperty.return_value = value
    assert lc.shows_counts(node) is shown


def layer(layer_id):
    found = MagicMock(name=layer_id)
    found.id.return_value = layer_id
    return found


@pytest.fixture
def made(monkeypatch):
    """A LegendCounts on a project of three layers: « a » shows its counts, « b » does not, « c » has no node."""
    layers = {name: layer(name) for name in "abc"}
    nodes = {"a": MagicMock(), "b": MagicMock()}
    nodes["a"].customProperty.return_value = 1
    nodes["b"].customProperty.return_value = 0
    project = MagicMock()
    project.mapLayers.return_value = dict(layers)
    project.layerTreeRoot.return_value.findLayer.side_effect = nodes.get
    monkeypatch.setattr(lc, "QgsProject", MagicMock(instance=MagicMock(return_value=project)))
    view = MagicMock()
    counts = lc.LegendCounts(lambda: view)
    return counts, layers, view, project


def filtered(counts, *changed):
    for one in changed:
        counts.sender = MagicMock(return_value=one)
        counts._filtered()


def test_every_layer_of_the_project_is_watched_once(made):
    counts, layers, _view, _project = made
    counts._watch(list(layers.values()))
    for one in layers.values():
        one.subsetStringChanged.connect.assert_called_once_with(counts._filtered)


def test_only_the_layers_that_show_their_counts_are_counted_again(made):
    counts, layers, view, _project = made
    filtered(counts, layers["a"], layers["b"], layers["c"], layers["a"])
    counts._refresh()
    view.refreshLayerSymbology.assert_called_once_with("a")
    view.refreshLayerSymbology.reset_mock()
    counts._refresh()  # nothing changed since
    view.refreshLayerSymbology.assert_not_called()


def test_a_layer_removed_is_not_counted(made):
    counts, layers, view, _project = made
    filtered(counts, layers["a"])
    counts._forget(["a"])
    counts._refresh()
    view.refreshLayerSymbology.assert_not_called()


def test_without_an_interface_nothing_is_counted(monkeypatch, made):
    counts, layers, view, _project = made
    counts._view = lambda: None
    filtered(counts, layers["a"])
    counts._refresh()
    view.refreshLayerSymbology.assert_not_called()


def test_teardown_lets_go_of_its_own_slots_only(made):
    counts, layers, _view, project = made
    counts.teardown()
    project.layersAdded.disconnect.assert_called_once_with(counts._watch)
    project.layersRemoved.disconnect.assert_called_once_with(counts._forget)
    for one in layers.values():
        one.subsetStringChanged.disconnect.assert_called_once_with(counts._filtered)
