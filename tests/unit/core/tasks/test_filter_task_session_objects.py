# -*- coding: utf-8 -*-
"""
2026-12-27: a filter task notes the PostgreSQL database where it made views or buffer tables.

The end of the session drops them (LayerLifecycleService.cleanup_postgresql_session_views), once no layer is left to
give a connection. Method extracted from filter_task.py with ast, as the other tests of the task.
"""
import ast
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from infrastructure.database import temp_objects

pytestmark = pytest.mark.unit

_MODULE = Path(__file__).resolve().parents[4] / "core" / "tasks" / "filter_task.py"
_PKG = "fmtest_session_objects_pkg"
VIEW = "fm_temp_mv_session_0a349f07_84aa72da2b67"


def _methods():
    tree = ast.parse(_MODULE.read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "FilterEngineTask")
    return {n.name: n for n in cls.body if isinstance(n, ast.FunctionDef)}


@pytest.fixture
def noted(monkeypatch):
    """_note_session_objects of a task, and what it noted."""
    for name in ("", ".infrastructure", ".infrastructure.database"):
        monkeypatch.setitem(sys.modules, _PKG + name, types.ModuleType(_PKG + name))
    pg_connect = types.ModuleType("pg_connect")
    pg_connect.connection_identity = lambda uri, authcfg=None: (uri, authcfg)
    monkeypatch.setitem(sys.modules, f"{_PKG}.infrastructure.database.pg_connect", pg_connect)
    monkeypatch.setitem(sys.modules, f"{_PKG}.infrastructure.database.temp_objects", temp_objects)
    monkeypatch.setattr(temp_objects, "_PG_SESSION_DATABASES", {})
    namespace = {"__package__": f"{_PKG}.core.tasks", "QGIS_PROVIDER_POSTGRES": "postgres",
                 "provider_key_of": lambda layer: layer.providerType(),
                 "get_data_source_uri": lambda layer: (layer.source(), "auth1")}
    exec(compile(ast.Module(body=[_methods()["_note_session_objects"]], type_ignores=[]), str(_MODULE), "exec"), namespace)

    def run(names=(), token=None, provider="postgres"):
        layer = MagicMock()
        layer.providerType.return_value, layer.source.return_value = provider, "uri"
        namespace["_note_session_objects"](types.SimpleNamespace(
            source_layer=layer, _created_mv_names=set(names),
            task_parameters={"task": {"_fm_buffer_table_task_token": token} if token else {}}))
        return temp_objects.pg_session_databases()
    return run


def test_the_database_and_the_views_of_the_task(noted):
    assert noted({VIEW}) == [(("uri", "auth1"), {VIEW})]


def test_a_buffer_table_alone_is_enough(noted):
    assert noted(token="0123") == [(("uri", "auth1"), set())]


def test_nothing_made_nothing_noted(noted):
    assert noted() == []
    assert noted({VIEW}, provider="ogr") == []


def test_finished_notes_them():
    calls = [node.func.attr for node in ast.walk(_methods()["finished"])
             if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)]
    assert "_note_session_objects" in calls
