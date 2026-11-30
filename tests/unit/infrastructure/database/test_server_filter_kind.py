# -*- coding: utf-8 -*-
"""What ``safe_set_subset_string`` keeps of a failure of a server filter (2026-11-30).

The failure is a ``ServerFilterError`` the caller reads back with ``last_server_filter_kind``: ``timeout`` (the delay of the
server was spent, asking again may work) or ``unreached`` (no word on why: a slow service can be the cause). The kind is an
attribute of the error: ``safe_set_subset_string`` never imports the module of the asynchronous job to know it, so that a
module that does not load cannot replace its ``return False`` by an ``ImportError``.
"""
import ast
import pathlib

import pytest

pytestmark = pytest.mark.unit

ROOT = pathlib.Path(__file__).resolve().parents[4]


def _function(relative, name):
    tree = ast.parse((ROOT / relative).read_text(encoding="utf-8"))
    return next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == name)


def test_the_failure_of_a_server_filter_is_remembered_without_an_import():
    function = _function("infrastructure/database/sql_utils.py", "safe_set_subset_string")
    handlers = [node for node in ast.walk(function) if isinstance(node, ast.ExceptHandler)
                and getattr(node.type, "id", "") == "ServerFilterError"]
    assert handlers
    for handler in handlers:
        imports = [node for node in ast.walk(handler) if isinstance(node, ast.ImportFrom)
                   and "server_subset_job" in (node.module or "")]
        assert not imports, "an import in the handler turns a refusal into an ImportError when the module does not load"
        assert "kind" in ast.dump(handler)


def test_the_errors_of_the_job_carry_their_kind():
    source = (ROOT / "adapters" / "qgis" / "server_subset_job.py").read_text(encoding="utf-8")
    classes = {node.name: node for node in ast.parse(source).body if isinstance(node, ast.ClassDef)}
    kinds = {}
    for name in ("ServerFilterTimeout", "ServerFilterUnreached"):
        for node in classes[name].body:
            if isinstance(node, ast.Assign) and node.targets[0].id == "kind":
                kinds[name] = node.value.value
    assert kinds == {"ServerFilterTimeout": "timeout", "ServerFilterUnreached": "unreached"}


def test_the_memory_of_the_kind_follows_the_last_failure():
    """Loaded for real: the kind of a failure is remembered by layer and forgotten by the next attempt."""
    source = (ROOT / "adapters" / "qgis" / "server_filter_translation.py").read_text(encoding="utf-8")
    start = source.index("_LAST_ERRORS = WeakKeyDictionary()")
    end = source.index("def _tr(text):")
    namespace = {"WeakKeyDictionary": __import__("weakref").WeakKeyDictionary}
    exec(compile(source[start:end], "memory", "exec"), namespace)  # noqa: S102 - the two small functions under test

    class Layer:
        pass
    layer = Layer()
    remember, kind, timed_out = (namespace["remember_server_filter_error"], namespace["last_server_filter_kind"],
                                 namespace["last_server_filter_timed_out"])
    remember(layer, "late", kind="timeout")
    assert kind(layer) == "timeout" and timed_out(layer) is True
    remember(layer, "rejected", kind="unreached")
    assert kind(layer) == "unreached" and timed_out(layer) is False
    remember(layer, "no kind said")
    assert kind(layer) == ""
    remember(layer, "")
    assert kind(layer) == "" and namespace["last_server_filter_error"](layer) == ""
