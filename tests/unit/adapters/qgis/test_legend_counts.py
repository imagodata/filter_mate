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
    forgotten = MagicMock()
    monkeypatch.setattr(lc, "forget_counts", forgotten)
    view = MagicMock()
    counts = lc.LegendCounts(lambda: view)
    return counts, layers, view, project, forgotten


def emitted(counts, slot, *senders):
    for one in senders:
        counts.sender = MagicMock(return_value=one)
        slot()


def test_every_layer_of_the_project_is_watched_once(made):
    counts, layers, _view, _project, _forgotten = made
    counts._watch(list(layers.values()))
    for one in layers.values():
        one.subsetStringChanged.connect.assert_called_once_with(counts._filtered)
        one.symbolFeatureCountMapChanged.connect.assert_called_once_with(counts._counted)


def test_only_the_layers_that_show_their_counts_are_counted_again(made):
    counts, layers, view, _project, forgotten = made
    emitted(counts, counts._filtered, layers["a"], layers["b"], layers["c"], layers["a"])
    counts._refresh()
    forgotten.assert_called_once_with(layers["a"])
    view.refreshLayerSymbology.assert_called_once_with("a")
    view.refreshLayerSymbology.reset_mock()
    counts._refresh()  # nothing changed since
    view.refreshLayerSymbology.assert_not_called()


def test_a_count_that_may_have_read_the_filter_before_is_made_again(made):
    counts, layers, view, _project, _forgotten = made
    for _filter in range(2):  # a second filter while the first count runs: QGIS starts no other
        emitted(counts, counts._filtered, layers["a"])
        counts._refresh()
    view.refreshLayerSymbology.reset_mock()
    emitted(counts, counts._counted, layers["a"])  # the first count ends
    counts._refresh()
    view.refreshLayerSymbology.assert_called_once_with("a")
    view.refreshLayerSymbology.reset_mock()
    emitted(counts, counts._counted, layers["a"])  # the last one ends: nothing more
    counts._refresh()
    view.refreshLayerSymbology.assert_not_called()


def test_a_count_asked_once_is_not_made_again(made):
    counts, layers, view, _project, _forgotten = made
    emitted(counts, counts._filtered, layers["a"])
    counts._refresh()
    view.refreshLayerSymbology.reset_mock()
    emitted(counts, counts._counted, layers["a"], layers["b"])  # « b »: counted by QGIS itself
    counts._refresh()
    view.refreshLayerSymbology.assert_not_called()


def test_a_layer_removed_is_let_go(made):
    counts, layers, view, _project, _forgotten = made
    emitted(counts, counts._filtered, layers["a"])
    counts._forget(["a"])
    counts._refresh()
    view.refreshLayerSymbology.assert_not_called()
    layers["a"].subsetStringChanged.disconnect.assert_called_once_with(counts._filtered)
    layers["a"].symbolFeatureCountMapChanged.disconnect.assert_called_once_with(counts._counted)


def test_without_an_interface_nothing_is_counted(made):
    counts, layers, view, _project, _forgotten = made
    counts._view = lambda: None
    emitted(counts, counts._filtered, layers["a"])
    counts._refresh()
    view.refreshLayerSymbology.assert_not_called()


def test_teardown_lets_go_of_its_own_slots_only(made):
    counts, layers, _view, project, _forgotten = made
    counts.teardown()
    project.layersAdded.disconnect.assert_called_once_with(counts._watch)
    project.layersWillBeRemoved.disconnect.assert_called_once_with(counts._forget)
    for one in layers.values():
        one.subsetStringChanged.disconnect.assert_called_once_with(counts._filtered)


def test_forget_counts_by_the_slot_of_the_layer(monkeypatch):
    meta = MagicMock()
    monkeypatch.setattr(lc, "QMetaObject", meta)
    one = layer("a")
    one.metaObject.return_value.indexOfMethod.return_value = 104
    lc.forget_counts(one)
    one.metaObject.return_value.indexOfMethod.assert_called_once_with("invalidateSymbolCountedFlag()")
    meta.invokeMethod.assert_called_once_with(one, "invalidateSymbolCountedFlag")
    one.setRenderer.assert_not_called()


def test_forget_counts_without_the_slot_sets_its_renderer_again(monkeypatch):
    meta = MagicMock()
    monkeypatch.setattr(lc, "QMetaObject", meta)
    one = layer("a")
    one.metaObject.return_value.indexOfMethod.return_value = -1
    lc.forget_counts(one)
    meta.invokeMethod.assert_not_called()
    one.setRenderer.assert_called_once_with(one.renderer.return_value.clone.return_value)
