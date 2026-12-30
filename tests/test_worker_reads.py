# -*- coding: utf-8 -*-
"""
2026-12-30: what may run in the worker of a task asks the features of a layer through ``layer_facts.layer_features``.

Since QGIS 4.4 each ``layer.getFeatures()`` takes the variables of the project, which the main thread throws away when
a layer is added or removed: called in a worker meanwhile, it crashed QGIS, whatever the layer. The same for the scopes
of the project, in every version: ``source_refusal.layer_context`` has them read on the main thread.
(tests/qgis_headless/check_worker_reads_spare_the_project.py plays both on QGIS.)
"""
import ast
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
# Where the engines of the tasks are
FOLDERS = ("core", "adapters/backends", "adapters/qgis", "adapters/repositories", "infrastructure", "filtermate_core")
READS = {
    # A source made on the main thread before, or the layer on the main thread
    "adapters/qgis/async_query.py": "sources taken with the task; ImmediateRead and the reads in slices: main thread",
    "adapters/qgis/coverage_layers/target_appliers.py": "a source taken with the task",
    "adapters/qgis/layer_clone.py": "a clone is made on the main thread",
    "adapters/qgis/main_thread_reads.py": "the reads made on the main thread",
    "adapters/qgis/remote_materializer.py": "what feature_source gave, kept beside its iterator",
    "adapters/qgis/server_subset_job.py": "a provider",
    "adapters/qgis/whole_layer.py": "the panel, on the main thread",
    "core/tasks/expression_evaluation_task.py": "a source taken with the task, or the layer on the main thread",
    "core/tasks/initialization_handler.py": "when the task is created",
    "filtermate_core/domain/layer_facts.py": "layer_features",
    "infrastructure/utils/layer_reading.py": "sources taken with the task",
}
SCOPES = {
    "adapters/backends/source_refusal.py": "layer_context",
    "adapters/qgis/async_query.py": "worker_expression_context, on the main thread",
    "adapters/qgis/expression_adapter.py": "no task uses it",
}


def _calling(name):
    """The modules of FOLDERS that call ``<something>.name(...)``."""
    found = set()
    for folder in FOLDERS:
        for path in (ROOT / folder).rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            if any(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == name
                   for node in ast.walk(tree)):
                found.add(path.relative_to(ROOT).as_posix())
    return found


def test_no_engine_reads_a_layer_by_itself():
    assert _calling("getFeatures") == set(READS), "read it through layer_facts.layer_features, or say why here"


def test_no_engine_takes_the_scopes_of_the_project_by_itself():
    assert _calling("globalProjectLayerScopes") == set(SCOPES), "source_refusal.layer_context, or say why here"
    assert not _calling("projectScope")
