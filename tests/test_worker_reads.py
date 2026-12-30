# -*- coding: utf-8 -*-
"""
2026-12-30: what may run in the worker of a task asks the features of a layer through ``layer_facts.layer_features``.

Since QGIS 4.4 whatever reads a layer (``getFeatures``, ``selectedFeatures``, a feature source...) takes the variables
of the project, which the main thread throws away when a layer is added or removed: in a worker, at the same moment, it
crashed QGIS, whatever the layer. The same for the scopes of the project, in every version:
``source_refusal.layer_context`` has them read on the main thread.
(tests/qgis_headless/check_worker_reads_spare_the_project.py plays both on QGIS.)

The panels, the agent and the public API (adapters/modules, agent, public_api, native_filter) read on the main thread,
or in a task of adapters/qgis/async_query.py, whose source was taken with it: they are not looked at here.
"""
import ast
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
# Where the engines of the tasks are
FOLDERS = ("core", "adapters/backends", "adapters/qgis", "adapters/repositories", "infrastructure", "filtermate_core")
METHODS = {"getFeatures", "selectedFeatures", "getSelectedFeatures", "materialize", "selectAll", "selectByExpression",
           "selectByRect", "featureSource", "writeAsVectorFormatV3", "globalProjectLayerScopes", "projectScope"}
MADE = {"QgsVectorLayerFeatureSource", "QgsVectorLayerSelectedFeatureSource"}

MAIN = "called on the main thread"
TAKEN = "reads a source the main thread made"
KNOWN = {
    # What the others go through
    "filtermate_core/domain/layer_facts.py::layer_features": "the layer, on the main thread or before QGIS 4.4",
    "filtermate_core/domain/layer_facts.py::_features_kept_with": TAKEN,
    "adapters/backends/source_refusal.py::layer_context": MAIN,
    "adapters/backends/source_refusal.py::selected_features": "on the main thread, or a FeatureReading",
    "infrastructure/utils/layer_reading.py::source_for_workers": MAIN,
    "infrastructure/utils/layer_reading.py::with_its_variables": MAIN,
    "infrastructure/utils/layer_reading.py::_selected_source": MAIN,
    "infrastructure/utils/layer_reading.py::_whole_source": MAIN,
    "infrastructure/utils/layer_reading.py::LayerReading._open_features": MAIN,
    "infrastructure/utils/layer_reading.py::LayerReading.getFeatures": TAKEN,
    "infrastructure/utils/layer_reading.py::FeatureReading.extent": TAKEN,
    "infrastructure/utils/layer_reading.py::FeatureReading.featureCount": TAKEN,
    "infrastructure/utils/layer_reading.py::FeatureReading.to_layer": TAKEN,
    "adapters/qgis/main_thread_reads.py::_Iteration.features": MAIN,
    # Tasks with a source of their own
    "adapters/qgis/async_query.py::task_source": "on the main thread, or before QGIS 4.3 (own_source)",
    "adapters/qgis/async_query.py::_CalculatedSource.getFeatures": TAKEN,
    "adapters/qgis/async_query.py::SnapshotQueryTask.features": TAKEN,
    "adapters/qgis/coverage_layers/target_appliers.py::VectorTargetJob.__init__": MAIN,
    "adapters/qgis/coverage_layers/target_appliers.py::VectorTargetJob._unfiltered_source": MAIN,
    "adapters/qgis/coverage_layers/target_appliers.py::VectorTargetJob._compute_local": TAKEN,
    "adapters/qgis/remote_materializer.py::_read_once": "what feature_source gave, kept beside its iterator",
    "adapters/qgis/server_subset_job.py::_PrepareTask.run": "a provider",
    "adapters/qgis/coverage_layers/raster_statistics_task.py::RasterStatisticsTask.__init__": "a raster",
    "adapters/qgis/coverage_layers/raster_statistics_task.py::RasterStatisticsTask.run": "a raster",
    "core/tasks/expression_evaluation_task.py::ExpressionEvaluationTask._prepare_feature_source": MAIN,
    "core/tasks/expression_evaluation_task.py::ExpressionEvaluationTask._iterate_features": TAKEN,
    # On the main thread
    "adapters/qgis/async_query.py::SlicedRead.features": MAIN,
    "adapters/qgis/async_query.py::ImmediateRead.features": MAIN,
    "adapters/qgis/async_query.py::worker_expression_context": MAIN,
    "adapters/qgis/expression_adapter.py::create_expression": "no task calls it",
    "adapters/qgis/layer_clone.py::_finds_its_features": MAIN,
    "adapters/qgis/whole_layer.py::shows": MAIN,
    "core/tasks/collectors/feature_collector.py::FeatureCollector.collect_from_selection": "called by finished()",
    "core/tasks/expression_evaluation_task.py::ExpressionEvaluationTask._prepare_context": MAIN,
    "core/tasks/initialization_handler.py::InitializationHandler.chosen_shapes": MAIN,
    # Exposed: QGIS reads the layer by itself, in the thread that calls it
    "adapters/backends/ogr/filter_executor.py::execute_ogr_spatial_selection": "exposed; no filter goes there any more",
    "adapters/qgis/stream_copy.py::StreamCopyTask._copy_geojson": "exposed: QGIS writes the file",
    "core/export/layer_exporter.py::LayerExporter.export_single_layer": "exposed: QGIS writes the file",
    "core/export/layer_exporter.py::LayerExporter._export_to_gpkg_reproject": "exposed: QGIS writes the file",
}


def _reads():
    """``file::function`` of all that uses METHODS or MADE in FOLDERS."""
    found = set()

    def walk(node, path, inside):
        for child in ast.iter_child_nodes(node):
            if (isinstance(child, ast.Attribute) and child.attr in METHODS | MADE
                    or isinstance(child, ast.Name) and child.id in MADE):
                found.add(f"{path}::{'.'.join(inside)}")
            named = isinstance(child, (ast.FunctionDef, ast.ClassDef))
            walk(child, path, inside + [child.name] if named else inside)

    for folder in FOLDERS:
        for path in (ROOT / folder).rglob("*.py"):
            walk(ast.parse(path.read_text(encoding="utf-8")), path.relative_to(ROOT).as_posix(), [])
    return found


def test_no_engine_reads_a_layer_by_itself():
    reads = _reads()
    assert not reads - set(KNOWN), "read it through layer_facts.layer_features (layer_context), or say why in KNOWN"
    assert not set(KNOWN) - reads, "gone: take it out of KNOWN"
