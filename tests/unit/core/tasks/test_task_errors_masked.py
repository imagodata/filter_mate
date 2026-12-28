# -*- coding: utf-8 -*-
"""
2026-12-28: what a failed filter task writes for the user carries no secret of a connection.

The error of a provider quotes its connection: ``password='…'``, the key of an address. Two places gave it as
it came: the line that ``execute_geometric_filtering`` writes to the log panel of QGIS, and the message bar of
``FinishedHandler`` ("Exception: …"), which ends in the screenshots sent for help.

The method of FilterEngineTask is extracted from filter_task.py with ast (the plugin module is never imported).
"""
import ast
import importlib.util
import logging
import sys
import types
import typing
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from infrastructure.logging.redaction import mask_sensitive_text

pytestmark = pytest.mark.unit

PLUGIN_ROOT = Path(__file__).resolve().parents[4]
ROOT = "filter_mate"
SECRET = "hunter2-Zq9"
ERRORS = (
    f"connection to server failed: dbname='gis' host=db.example.org user='ana' password='{SECRET}'",
    f"HTTP 403 for https://tiles.example.org/wfs?service=WFS&token={SECRET}",
    f"cannot open postgresql://ana:{SECRET}@db.example.org:5432/gis",
)


def _package(name):
    module = types.ModuleType(name)
    module.__path__ = []
    return module


def _finished_handler():
    log_module = types.ModuleType(f"{ROOT}.infrastructure.logging")
    log_module.setup_logger = lambda *args, **kwargs: logging.getLogger("fm_test_task_errors_masked")
    config_module = types.ModuleType(f"{ROOT}.config.config")
    config_module.ENV_VARS = {}
    wording = types.ModuleType(f"{ROOT}.infrastructure.wording")
    wording.labelled = lambda label, text: f"{label} {text}"
    completion = types.ModuleType(f"{ROOT}.core.tasks.task_completion_handler")
    for name in ("display_warning_messages", "should_skip_subset_application", "apply_pending_subset_requests",
                 "schedule_canvas_refresh", "cleanup_memory_layer"):
        setattr(completion, name, MagicMock())
    stubs = {
        ROOT: _package(ROOT),
        f"{ROOT}.core": _package(f"{ROOT}.core"),
        f"{ROOT}.core.tasks": _package(f"{ROOT}.core.tasks"),
        f"{ROOT}.core.tasks.task_completion_handler": completion,
        f"{ROOT}.infrastructure": _package(f"{ROOT}.infrastructure"),
        f"{ROOT}.infrastructure.logging": log_module,
        f"{ROOT}.infrastructure.wording": wording,
        f"{ROOT}.config": _package(f"{ROOT}.config"),
        f"{ROOT}.config.config": config_module,
    }
    saved = {key: sys.modules.get(key) for key in stubs}
    sys.modules.update(stubs)
    try:
        spec = importlib.util.spec_from_file_location(
            f"{ROOT}.core.tasks._fm_test_task_errors_masked", PLUGIN_ROOT / "core" / "tasks" / "finished_handler.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        for key, value in saved.items():
            if value is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = value


@pytest.fixture
def finished(monkeypatch):
    module = _finished_handler()
    monkeypatch.setattr(module, "QCoreApplication",
                        types.SimpleNamespace(translate=lambda context, text: text), raising=False)
    monkeypatch.setattr(module, "Qgis", MagicMock())
    lines = []
    monkeypatch.setattr(module, "logger", types.SimpleNamespace(
        error=lambda text, *args: lines.append(text), warning=lambda text, *args: lines.append(text)))
    return types.SimpleNamespace(handler=module.FinishedHandler(), iface=MagicMock(), lines=lines)


@pytest.mark.parametrize("error", ERRORS)
def test_the_message_bar_of_a_failed_task_shows_no_secret(finished, error):
    finished.handler._handle_exception_result(True, RuntimeError(error), "FilterLayers", finished.iface)
    category, shown, _level = finished.iface.messageBar.return_value.pushMessage.call_args[0]
    assert category == "FilterLayers"
    assert SECRET not in shown and "***" in shown
    assert shown.startswith("Exception: ") and "example.org" in shown  # the rest stays, to find what failed
    assert all(SECRET not in line for line in finished.lines) and len(finished.lines) == 2


def test_the_failure_is_still_raised_as_it_came(finished):
    error = RuntimeError(ERRORS[0])
    with pytest.raises(RuntimeError) as raised:
        finished.handler._handle_exception_result(False, error, "FilterLayers", finished.iface)
    assert raised.value is error  # the object is not rewritten: only what is shown is masked


@pytest.fixture
def geometric(monkeypatch):
    tree = ast.parse((PLUGIN_ROOT / "core" / "tasks" / "filter_task.py").read_text(encoding="utf-8"))
    imported = [alias.name for node in tree.body if isinstance(node, ast.ImportFrom)
                and (node.module or "").endswith("infrastructure.logging.redaction") for alias in node.names]
    assert imported == ["mask_sensitive_text"]  # the name the method uses is the one of the redaction module
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "FilterEngineTask")
    method = next(node for node in cls.body if isinstance(node, ast.FunctionDef)
                  and node.name == "execute_geometric_filtering")
    holder = ast.ClassDef(name="_Task", bases=[], keywords=[], body=[method], decorator_list=[])
    namespace = {"logger": MagicMock(), "name_of": lambda layer: "cables", "QgsVectorLayer": object,
                 "Dict": typing.Dict, "Any": typing.Any, "mask_sensitive_text": mask_sensitive_text}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[holder], type_ignores=[])), "filter_task.py", "exec"),
         namespace)
    written = []
    core = types.ModuleType("qgis.core")
    core.QgsMessageLog = types.SimpleNamespace(logMessage=lambda text, tag, level: written.append((text, tag)))
    core.Qgis = types.SimpleNamespace(Critical=2)
    monkeypatch.setitem(sys.modules, "qgis.core", core)
    task = namespace["_Task"]()
    task._get_expression_builder = MagicMock()
    return types.SimpleNamespace(task=task, written=written)


@pytest.mark.parametrize("error", ERRORS)
def test_the_qgis_log_of_a_failed_geometric_filter_shows_no_secret(geometric, error):
    orchestrator = MagicMock()
    orchestrator.orchestrate_geometric_filter.side_effect = RuntimeError(error)
    geometric.task._get_filter_orchestrator = lambda: orchestrator
    with pytest.raises(RuntimeError) as raised:
        geometric.task.execute_geometric_filtering("postgresql", object(), {})
    assert str(raised.value) == error  # raised as it came, for finished()
    (text, tag), = geometric.written
    assert tag == "FilterMate" and text.startswith("FilterMate ERROR: RuntimeError: ")
    assert SECRET not in text and "***" in text and "example.org" in text
