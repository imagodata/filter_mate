# -*- coding: utf-8 -*-
"""Unfilter of FILTERING is a step Undo takes back (audit of 2026-12-08, H6), and finds the other filtered layers (H12).

Simon decided on 2026-12-08 that Unfilter removes every filter, as its message says, and Undo stays the step back.
The task cleared the layers (filtering_orchestrator.execute_unfiltering) without any step: Undo could not take an
Unfilter back. Without layers to filter, Unfilter and Reset look for every filtered layer of the project
(_build_all_filtered_layers): that read a key PROJECT_LAYERS does not hold, its list was always empty.

The methods are extracted from filter_mate_app.py with ast; the plugin module is never imported.
"""
import ast
import logging
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

_APP = Path(__file__).resolve().parents[1].parent / "filter_mate_app.py"


class _Vector:
    def __init__(self, layer_id, subset):
        self._id, self._subset = layer_id, subset

    def id(self):
        return self._id

    def name(self):
        return self._id

    def subsetString(self):
        return self._subset


def _method(name, **names):
    tree = ast.parse(_APP.read_text(encoding="utf-8"))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "FilterMateApp")
    method = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == name)
    namespace = {"logger": logging.getLogger("test"), **names}
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(_APP), "exec"), namespace)
    return namespace[name]


def _parameters_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("fm_unfilter_parameters", _APP.parent / "adapters" / "native_filter" / "parameters.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_an_unfilter_reads_the_layers_before_it_runs_as_a_filter_does():
    get_task_parameters = _method("get_task_parameters", is_layer_source_available=lambda layer: True,
                                  _get_option_value=lambda value, default: default,
                                  build_filter_task_parameters=_parameters_module().build_filter_task_parameters)
    layer = _Vector("layer-1", '"id" > 3')
    builder = MagicMock()
    builder.validate_current_layer_for_task.return_value = None
    builder.sync_ui_to_project_layers.return_value = {"infos": {}}
    builder.get_and_validate_features.return_value = ([], "")
    builder.determine_skip_source_filter.return_value = False
    read = []
    app = SimpleNamespace(
        tasks_descriptions={"unfilter": "Unfiltering"}, dockwidget=SimpleNamespace(current_layer=layer, forced_backends={}),
        _get_task_builder=lambda: builder, _build_layers_to_filter=lambda current_layer: [],
        _build_all_filtered_layers=lambda current_layer: [],
        _build_common_task_params=lambda features, expression, layers, include_history: {"session_id": "s"},
        _initialize_filter_history=lambda *args: read.append(args),
        PROJECT_LAYERS={"layer-1": {}}, PROJECT=MagicMock(), session_id="s", CONFIG_DATA={})

    get_task_parameters(app, "unfilter")

    assert len(read) == 1 and read[0][0] is layer


def test_an_unfilter_without_layers_to_filter_finds_the_other_filtered_layers():
    build = _method("_build_all_filtered_layers", is_valid_layer=lambda layer: True, QgsVectorLayer=_Vector)
    layers = {"source": _Vector("source", "a"), "roads": _Vector("roads", '"type" = 2'), "rivers": _Vector("rivers", "")}
    app = SimpleNamespace(
        PROJECT=SimpleNamespace(mapLayer=layers.get),
        PROJECT_LAYERS={layer_id: {"infos": {"layer_id": layer_id}} for layer_id in layers})

    found = build(app, layers["source"])

    assert found == [{"layer_id": "roads"}]
