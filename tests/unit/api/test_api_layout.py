# -*- coding: utf-8 -*-
"""The layout of ``filtermate_api`` holds (filtermate_api/README.md).

The stdio MCP server once took a rule from a module of REST routes, hence FastAPI, which the Python of an MCP
client does not have (2026-12-07): what the surfaces share stays out of ``server/``.
"""
import ast
from pathlib import Path

import pytest

API = Path(__file__).resolve().parents[3] / "filtermate_api"
MODULES = sorted(path for path in API.rglob("*.py"))
WEB = {"fastapi", "starlette", "uvicorn"}
HOST = {"qgis", "PyQt5", "PyQt6", "osgeo"}


def _imports(nodes):
    """``(root package, node)`` of every import under ``nodes``, the ones inside functions included."""
    for node in nodes:
        for child in ast.walk(node):
            if isinstance(child, ast.Import):
                for alias in child.names:
                    yield alias.name.split(".")[0], child
            elif isinstance(child, ast.ImportFrom) and not child.level:
                yield (child.module or "").split(".")[0], child


def _tree(path):
    return ast.parse(path.read_text(encoding="utf-8"))


def _name(path):
    return path.relative_to(API).as_posix()


def test_the_package_is_read():
    """A wrong path would leave every test below without a case, hence green."""
    assert len(MODULES) > 20 and API / "accessors" / "qgis.py" in MODULES


@pytest.mark.parametrize("path", [path for path in MODULES if _name(path) != "run_api.py"
                                  and not _name(path).startswith("server/")], ids=_name)
def test_fastapi_stays_in_the_rest_surface(path):
    found = sorted({root for root, _ in _imports(_tree(path).body) if root in WEB})
    assert not found, "%s imports %s: only server/ and run_api.py may" % (_name(path), ", ".join(found))


def _targets(path):
    """Where each import of ``path`` inside the package leads, as parts from the root of the package."""
    package = list(path.relative_to(API).parts[:-1])
    for node in ast.walk(_tree(path)):
        if isinstance(node, ast.ImportFrom) and node.level:
            base = package[:len(package) - (node.level - 1)] if node.level > 1 else package
            if node.level - 1 > len(package):
                continue  # above filtermate_api: a module of the plugin
            module = (node.module or "").split(".") if node.module else []
            for alias in node.names:
                yield base + module + [alias.name]
        elif isinstance(node, (ast.ImportFrom, ast.Import)):  # by its full name, as mcp/__main__.py does
            names = [alias.name for alias in node.names]
            dotted = [node.module + "." + name for name in names] if isinstance(node, ast.ImportFrom) else names
            for parts in (name.split(".") for name in dotted):
                if "filtermate_api" in parts[:-1]:
                    yield parts[parts.index("filtermate_api") + 1:]


@pytest.mark.parametrize("path", [path for path in MODULES if not _name(path).startswith("server/")], ids=_name)
def test_only_the_rest_surface_imports_server(path):
    """``server/`` holds FastAPI: a module that imports from it needs FastAPI too."""
    found = sorted({".".join(target) for target in _targets(path) if target[0] == "server"})
    assert not found, "%s imports %s" % (_name(path), ", ".join(found))


@pytest.mark.parametrize("path", MODULES, ids=_name)
def test_every_relative_import_leads_to_a_module(path):
    """An import inside a function runs in QGIS only: a module moved one package deeper keeps its dots right."""
    root = API.parent
    package = list(path.relative_to(root).parts[:-1])
    missing = []
    for node in ast.walk(_tree(path)):
        if not (isinstance(node, ast.ImportFrom) and node.level):
            continue
        assert node.level - 1 <= len(package), "%s line %d: above the plugin" % (_name(path), node.lineno)
        target = root.joinpath(*package[:len(package) - (node.level - 1)], *(node.module or "").split("."))
        if not (target.with_suffix(".py").is_file() or (target / "__init__.py").is_file()):
            missing.append("%s%s (line %d)" % ("." * node.level, node.module or "", node.lineno))
    assert not missing, "%s: %s" % (_name(path), ", ".join(missing))


def _only_for_types(node):
    """``if TYPE_CHECKING:``, which never runs."""
    test = node.test if isinstance(node, ast.If) else None
    return getattr(test, "id", getattr(test, "attr", None)) == "TYPE_CHECKING"


@pytest.mark.parametrize("path", MODULES, ids=_name)
def test_no_module_imports_qgis_at_its_top(path):
    """At the top of a module, QGIS and Qt are only tried (``accessors/main_thread.py``).

    It does not make every module importable without QGIS: ``agent_tools.py`` and ``accessors/qgis.py`` take
    rules from the ``core`` package of the plugin, which imports ``qgis.core`` (the tests give it a stand-in).
    """
    plain = [node for node in _tree(path).body
             if not isinstance(node, (ast.Try, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
             and not _only_for_types(node)]
    found = sorted({root for root, _ in _imports(plain) if root in HOST})
    assert not found, "%s imports %s at its top" % (_name(path), ", ".join(found))


@pytest.mark.parametrize("former", ["accessor.py", "qgis_accessor.py", "main_thread.py", "auth.py", "server.py",
                                    "routers"])
def test_no_alias_at_the_former_paths(former):
    """Decided on 2026-12-07: a moved module leaves nothing behind, the imports follow.

    A folder of ``__pycache__`` alone is not an alias: git leaves it where ``routers/`` was.
    """
    left = API / former
    assert not left.is_file() and not sorted(left.rglob("*.py"))
