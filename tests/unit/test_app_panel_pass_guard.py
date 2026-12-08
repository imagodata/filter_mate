# -*- coding: utf-8 -*-
"""A pass of a custom panel owns the layers it filters until it ends: FILTERING's Filter, Unfilter and Reset wait.

Methods extracted from filter_mate_app.py with ast, like the other app tests, so the plugin module is never imported.
"""
import ast
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

_APP = Path(__file__).resolve().parents[2] / "filter_mate_app.py"
_PKG = "fm_panel_guard_test"
_RUNNER = _PKG + ".adapters.modules.runner"
_FUNCTIONS = ("_api_operation_running", "_panel_pass_running", "_refuse_during_panel_pass")


def _namespace(said):
    tree = ast.parse(_APP.read_text(encoding="utf-8"))
    functions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in _FUNCTIONS]
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "FilterMateApp")
    methods = [node for node in cls.body if isinstance(node, ast.FunctionDef)
               and node.name in ("manage_task", "_execute_filter_task")]
    assert len(functions) == len(_FUNCTIONS) and len(methods) == 2
    holder = ast.ClassDef(name="_App", bases=[], keywords=[], body=methods, decorator_list=[])
    namespace = {"__package__": _PKG, "__name__": _PKG + ".filter_mate_app", "sys": sys, "logger": MagicMock(),
                 "QCoreApplication": types.SimpleNamespace(translate=lambda context, text: text),
                 "show_warning": said.append, "iface": MagicMock()}
    exec(compile(ast.fix_missing_locations(ast.Module(body=functions + [holder], type_ignores=[])), str(_APP),
                 "exec"), namespace)
    return namespace


@pytest.fixture
def guard(monkeypatch):
    said, runner = [], types.ModuleType(_RUNNER)
    runner._ACTIVE = False
    runner.pass_running = lambda: runner._ACTIVE
    monkeypatch.setitem(sys.modules, _RUNNER, runner)
    monkeypatch.delitem(sys.modules, _PKG + ".adapters.public_api.operations", raising=False)
    app = _namespace(said)["_App"]()
    app.tasks_descriptions = {}  # a task that gets past the guards stops at "Unknown task"
    return types.SimpleNamespace(app=app, runner=runner, said=said)


@pytest.mark.parametrize("task_name", ["filter", "unfilter", "reset"])
def test_filtering_waits_for_the_pass_of_a_panel_and_starts_when_it_ends(guard, task_name):
    guard.runner._ACTIVE = True
    assert guard.app.manage_task(task_name) is None
    assert guard.said == ["Wait for filtering to finish."]
    guard.runner._ACTIVE = False
    with pytest.raises(ValueError, match="Unknown task"):  # past the guards: it launches
        guard.app.manage_task(task_name)
    assert len(guard.said) == 1


def test_other_tasks_are_not_held_by_a_pass(guard):
    guard.runner._ACTIVE = True
    with pytest.raises(ValueError, match="Unknown task"):
        guard.app.manage_task("export")
    assert guard.said == []


def test_the_orchestrators_callback_waits_too(guard):
    guard.runner._ACTIVE = True
    state = types.ModuleType(_PKG + ".filtermate_core.filter.server_filter_state")
    state.server_filter_pending = lambda: False
    for name in ("", ".filtermate_core", ".filtermate_core.filter"):
        package = types.ModuleType(_PKG + name)
        package.__path__ = []
        sys.modules[package.__name__] = package
    sys.modules[state.__name__] = state
    try:
        assert guard.app._execute_filter_task("filter", {}) is None
    finally:
        for name in ("", ".filtermate_core", ".filtermate_core.filter", ".filtermate_core.filter.server_filter_state"):
            sys.modules.pop(_PKG + name, None)
    assert guard.said == ["Wait for filtering to finish."]


def test_the_runner_is_never_imported_by_the_guard(monkeypatch):
    monkeypatch.delitem(sys.modules, _RUNNER, raising=False)
    assert _namespace([])["_panel_pass_running"]() is False
    assert _RUNNER not in sys.modules
