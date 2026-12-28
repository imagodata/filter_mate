# -*- coding: utf-8 -*-
"""Unfilter of FILTERING is a step Undo takes back (audit of 2026-12-08, H6), and touches no layer it was not given.

Simon decided on 2026-12-08 that Unfilter removes every filter, as its message said, and Undo stays the step back. His
rule of 2026-12-17 replaces it: the button unfilters the active layer, a right click chooses the others
(ui/controllers/unfilter_menu_controller.py). The task still followed the first one until 2026-12-27: without layers to
filter, Unfilter and Reset looked for every filtered layer of the project (H12), so a script, or a click the menu could
not take, removed the filters of all the others.
The task cleared the layers (filtering_orchestrator.execute_unfiltering) without any step: Undo could not take an
Unfilter back.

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
    method.body = [node for node in method.body if not (isinstance(node, ast.ImportFrom) and node.level)]  # in names
    namespace = {"logger": logging.getLogger("test"), **names}
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(_APP), "exec"), namespace)
    return namespace[name]


def _parameters_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("fm_unfilter_parameters", _APP.parent / "adapters" / "native_filter" / "parameters.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _task_parameters(task_name, ticked, read):
    """(the source layer, the targets the task is given) with ``ticked`` in the list of layers to filter."""
    get_task_parameters = _method("get_task_parameters", is_layer_source_available=lambda layer: True,
                                  _get_option_value=lambda value, default: default,
                                  build_filter_task_parameters=_parameters_module().build_filter_task_parameters)
    layers = {"layer-1": _Vector("layer-1", '"id" > 3'), "roads": _Vector("roads", '"type" = 2'),
              "rivers": _Vector("rivers", "")}
    builder = MagicMock()
    builder.validate_current_layer_for_task.return_value = None
    builder.sync_ui_to_project_layers.return_value = {"infos": {}}
    builder.get_and_validate_features.return_value = ([], "")
    builder.determine_skip_source_filter.return_value = False
    app = SimpleNamespace(
        tasks_descriptions={"unfilter": "Unfiltering", "reset": "Resetting"},
        dockwidget=SimpleNamespace(current_layer=layers["layer-1"], forced_backends={}),
        _get_task_builder=lambda: builder, _build_layers_to_filter=lambda current_layer: list(ticked),
        _build_common_task_params=lambda features, expression, layers, include_history: {"layers": layers},
        _initialize_filter_history=lambda *args: read.append(args),
        PROJECT_LAYERS={layer_id: {"infos": {"layer_id": layer_id}} for layer_id in layers},
        PROJECT=SimpleNamespace(mapLayer=layers.get), session_id="s", CONFIG_DATA={})
    return layers["layer-1"], get_task_parameters(app, task_name)["task"]["layers"]


def test_an_unfilter_reads_the_layers_before_it_runs_as_a_filter_does():
    read = []
    source, _ = _task_parameters("unfilter", [], read)
    assert len(read) == 1 and read[0][0] is source


@pytest.mark.parametrize("task_name", ["unfilter", "reset"])
def test_without_layers_to_filter_the_other_filtered_layers_keep_their_filter(task_name, caplog):
    with caplog.at_level(logging.INFO, logger="test"):
        assert _task_parameters(task_name, [], [])[1] == []
    assert any("no layer to filter is ticked" in message for message in caplog.messages)


@pytest.mark.parametrize("task_name", ["unfilter", "reset"])
def test_the_layers_ticked_are_still_its_targets(task_name):
    assert _task_parameters(task_name, [{"layer_id": "roads"}], [])[1] == [{"layer_id": "roads"}]


def test_the_message_of_an_unfilter_names_the_layer_it_cleared():
    """« All filters cleared » was said while the layers not ticked keep theirs (review of 2026-12-28)."""
    told = []
    show = _method("_show_task_completion_message", should_show_message=lambda category: True,
                   shown_feature_count_or_none=lambda layer: 1234, show_info=told.append,
                   show_success_with_backend=lambda *args, **options: None,
                   QCoreApplication=SimpleNamespace(translate=lambda context, text: text))
    show(None, "unfilter", _Vector("communes", ""), "ogr", 1)
    show(None, "filter", _Vector("communes", ""), "ogr", 1)
    assert told == ["Filter cleared for 'communes': 1,234 features visible", "1,234 features visible in main layer"]
