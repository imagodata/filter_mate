# -*- coding: utf-8 -*-
"""How the plugin imports its core (filtermate_core/README.md).

Until 2026-12-07 each module moved to ``filtermate_core`` left a module at its former path that made
``sys.modules[old name]`` the moved one: two names for each class and each ``mock.patch`` target. They are gone.

What the alias did for a module loaded outside the plugin package (imported from the repository root, or by a
test that builds a package of its own) is done by the import itself: the relative form, then the top-level name.

Two copies of the core can then be loaded in one test run, ``filtermate_core`` and ``<package>.filtermate_core``:
the last test holds what the test files may leave in the second one.
"""
import ast
import functools
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ("adapters", "config", "core", "extensions", "filtermate_api", "infrastructure", "processing", "ui")


def _plugin_files():
    for package in PACKAGES:
        yield from sorted((ROOT / package).rglob("*.py"))
    yield from sorted(ROOT.glob("*.py"))


FILES = list(_plugin_files())


def _name(path):
    return path.relative_to(ROOT).as_posix()


@functools.lru_cache(maxsize=None)
def _tree(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    return tree, parents


def test_the_plugin_is_read():
    """A wrong path would leave every test below without a case, hence green."""
    assert len(FILES) > 300 and ROOT / "filter_mate.py" in FILES


@pytest.mark.parametrize("path", FILES, ids=_name)
def test_no_module_stands_for_another(path):
    """``sys.modules[__name__] = other``: what an alias of a moved module did."""
    tree, _ = _tree(path)
    found = [node.lineno for node in ast.walk(tree)
             if isinstance(node, ast.Assign) and any(
                 isinstance(target, ast.Subscript) and "modules" in ast.unparse(target.value)
                 and ast.unparse(target.slice) == "__name__" for target in node.targets)]
    assert not found, "%s replaces itself in sys.modules (line %s)" % (_name(path), found)


def _catches_import_error(handler):
    if handler.type is None:
        return True
    names = {node.id for node in ast.walk(handler.type) if isinstance(node, ast.Name)}
    return bool(names & {"ImportError", "ModuleNotFoundError", "Exception", "BaseException"})


def _guarded(node, parents):
    """In the body of a ``try`` that catches a failed import, or under ``TYPE_CHECKING``."""
    child = node
    while child in parents:
        parent = parents[child]
        if isinstance(parent, ast.Try) and child in parent.body and any(map(_catches_import_error, parent.handlers)):
            return True
        if isinstance(parent, ast.If) and "TYPE_CHECKING" in ast.unparse(parent.test):
            return True
        if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return False
        child = parent
    return False


def unguarded_core_imports(path):
    """Lines of the relative imports of the core that nothing catches."""
    tree, parents = _tree(path)
    depth = len(path.relative_to(ROOT).parts) - 1
    return [node.lineno for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.level == depth + 1
            and (node.module or "").split(".")[0] == "filtermate_core" and not _guarded(node, parents)]


@pytest.mark.parametrize("path", FILES, ids=_name)
def test_a_relative_import_of_the_core_can_fall_back(path):
    """Outside the plugin package the relative import fails, and a ``try`` catches it.

    Its handler goes on with the top-level name, or without the core where the code did so before (an optional
    feature): what a handler that names the core must name is the next test.
    """
    found = unguarded_core_imports(path)
    assert not found, "%s imports the core without a fallback (line %s)" % (_name(path), found)


def _core_imports(statements, level):
    """``{(module, names)}`` of the imports of the core among ``statements``; ``level`` 0 is the top-level name."""
    return {(node.module, tuple(sorted((alias.name, alias.asname) for alias in node.names)))
            for node in statements
            if isinstance(node, ast.ImportFrom) and node.level == level
            and (node.module or "").split(".")[0] == "filtermate_core"}


def mismatched_fallbacks(path):
    """Lines of the ``try`` whose handler imports the core by its top-level name, but not what the body imports."""
    tree, _ = _tree(path)
    depth = len(path.relative_to(ROOT).parts) - 1
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Try):
            relative = _core_imports(node.body, depth + 1)
            fallbacks = [_core_imports(handler.body, 0) for handler in node.handlers]
            if relative and any(fallback and fallback != relative for fallback in fallbacks):
                found.append(node.lineno)
    return found


def test_a_fallback_imports_what_its_try_imports():
    """The same modules and the same names in both halves: a module loaded outside the package gets what QGIS gets."""
    found = {_name(path): lines for path in FILES for lines in [mismatched_fallbacks(path)] if lines}
    assert not found


def test_the_check_sees_a_fallback_that_names_something_else(tmp_path, monkeypatch):
    package = tmp_path / "core" / "services"
    package.mkdir(parents=True)
    module = package / "sample.py"
    module.write_text(
        "try:\n"
        "    from ...filtermate_core.domain.layer_kind import LayerKind\n"
        "except ImportError:\n"
        "    from filtermate_core.domain.layer_kind import LayerKind\n"
        "try:\n"
        "    from ...filtermate_core.domain.filter_state import LayerSnapshot\n"
        "except ImportError:\n"
        "    from filtermate_core.domain.filter_states import LayerSnapshot\n"
        "try:\n"
        "    from ...filtermate_core.domain.cross_filter import CrossFilterRequest\n"
        "except ImportError:\n"
        "    CrossFilterRequest = None\n",
        encoding="utf-8")
    monkeypatch.setitem(globals(), "ROOT", tmp_path)
    assert mismatched_fallbacks(module) == [5]


def _is_module(name):
    base = ROOT.joinpath(*name.split("."))
    return base.with_name(base.name + ".py").is_file() or (base / "__init__.py").is_file()


def test_the_top_level_name_of_the_core_names_a_module():
    """``from filtermate_core.x import y`` is the half no import in QGIS runs: a wrong name would stay unseen."""
    missing = {}
    for path in FILES:
        tree, _ = _tree(path)
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and not node.level:
                names.add(node.module or "")
            elif isinstance(node, ast.Import):
                names.update(alias.name for alias in node.names)
        wrong = sorted(name for name in names if name.split(".")[0] == "filtermate_core" and not _is_module(name))
        if wrong:
            missing[_name(path)] = wrong
    assert _is_module("filtermate_core.domain.layer_kind") and not _is_module("filtermate_core.domain.nothing")
    assert not missing


def test_the_check_sees_an_unguarded_import(tmp_path, monkeypatch):
    """Line 1 and the import inside a function have no ``try``: both are found, the guarded one is not."""
    package = tmp_path / "core" / "services"
    package.mkdir(parents=True)
    module = package / "sample.py"
    module.write_text(
        "from ...filtermate_core.domain.layer_kind import LayerKind\n"
        "try:\n"
        "    from ...filtermate_core.domain.filter_state import LayerSnapshot\n"
        "except ImportError:\n"
        "    from filtermate_core.domain.filter_state import LayerSnapshot\n"
        "def later():\n"
        "    from ...filtermate_core.domain.cross_filter import CrossFilterRequest\n",
        encoding="utf-8")
    monkeypatch.setitem(globals(), "ROOT", tmp_path)
    assert unguarded_core_imports(module) == [1, 7]


SQL_FORMER = (  # the modules of filtermate_core/sql that left an alias under adapters/backends
    "postgresql/filter_chain_optimizer.py", "postgresql/mv_reference_tracker.py", "postgresql/optimizer.py",
    "postgresql/sql_safety.py", "spatialite/cache.py", "spatialite/index_manager.py",
    "spatialite/temp_table_manager.py",
)


def _former_paths():
    """Where an alias of a module of the core was, or would be: the same path under ``core/``."""
    core = ROOT / "filtermate_core"
    former = [(Path("core") / path.relative_to(core)).as_posix()
              for path in sorted(core.rglob("*.py")) if path.name != "__init__.py"]
    return former + ["adapters/backends/" + name for name in SQL_FORMER]


def test_no_alias_at_the_former_paths():
    former = _former_paths()
    assert len(former) > 50 and "core/domain/layer_kind.py" in former and "core/ports/qgis_port.py" in former
    assert not [path for path in former if (ROOT / path).exists()]


def test_no_test_file_leaves_a_stand_in_of_the_core(request):
    """``filter_mate`` is a package many test files build and share (tests/conftest.py records what they left).

    A stand-in left at ``filter_mate.filtermate_core.x`` is the module ``x`` of the core for every module loaded
    after that file. The file that installs one puts back what was there once its module under test is loaded,
    as tests/unit/adapters/backends/ogr/test_expression_builder_queue.py does.
    """
    left = getattr(request.config, "_filtermate_core_stand_ins", None)
    assert left is not None, "tests/conftest.py did not look"
    assert not left, "left in sys.modules by a test file: %s" % ", ".join(left)
