# -*- coding: utf-8 -*-
"""2026-12-23: a connection that loaded mod_spatialite cannot load anything else afterwards.

``enable_load_extension(True)`` opens two doors: ``conn.load_extension()`` for the code, and the SQL function
``load_extension()`` for any text run on the connection. Six places opened them to load Spatialite and left them
open. The filter of a layer, a favourite, the id of a layer: what reached such a connection as SQL could load a
library of its choice. They are shut again as soon as Spatialite is loaded, or could not be, as
``qgis.utils.spatialite_connect`` does.

Each function is the real one, taken from its file with ast (the two fallbacks only exist when an import fails),
on a real sqlite connection whose ``load_extension`` needs no library: what is tested is the door, not Spatialite.
"""
import ast
import logging
import sqlite3
import types
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
# The tests that open a door need a Python that has one; the reading of the sources does not.
with_extension_loading = pytest.mark.skipif(not hasattr(sqlite3.Connection, "enable_load_extension"),
                                            reason="this Python was built without extension loading")

ROOT = Path(__file__).resolve().parents[4]
# Everything but what is no code of the plugin: a new package is read without being named here.
NOT_PRODUCT = {"tests", "docs", "scripts", "website", "dist", "build", "logs", "i18n", "icons", "resources",
               "knowledge", "skills", "node_modules", "__pycache__"}

# file, function: the four that return the connection they opened
CONNECTORS = [
    ("infrastructure/utils/task_utils.py", "spatialite_connect"),
    ("filtermate_core/sql/spatialite/connect.py", "spatialite_connect"),
    ("adapters/backends/spatialite/backend.py", "spatialite_connect"),  # fallback, in an except ImportError
    ("filtermate_core/sql/spatialite/temp_table_manager.py", "spatialite_connect"),  # fallback too
]


def _function(relative, name, **names):
    """The function ``name`` of ``relative``, wherever it is defined in the file, compiled alone."""
    tree = ast.parse((ROOT / relative).read_text(encoding="utf-8"))
    node = next(item for item in ast.walk(tree) if isinstance(item, ast.FunctionDef) and item.name == name)
    scope = {"logger": logging.getLogger("fm_extension_door_test"), "SQLITE_TIMEOUT": 60.0, **names}
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(ROOT / relative), "exec"), scope)  # nosec B102
    return scope[name]


@pytest.fixture
def sqlite(monkeypatch):
    """``sqlite3`` whose connections "load" a library without a file, or refuse every one (``loads = False``)."""
    opened = []

    class Connection(sqlite3.Connection):
        loads = True

        def load_extension(self, *args, **kwargs):
            if not type(self).loads:
                raise sqlite3.OperationalError("the specified module could not be found")

        def close(self):  # kept open for the probe, closed for good below
            pass

    real_connect = sqlite3.connect

    def connect(*args, **kwargs):
        opened.append(real_connect(*args, factory=Connection, **kwargs))
        return opened[-1]

    shim = types.ModuleType("fm_sqlite3_shim")
    shim.__dict__.update({key: value for key, value in vars(sqlite3).items() if not key.startswith("__")})
    shim.connect, shim.opened, shim.Connection, shim.real_connect = connect, opened, Connection, real_connect
    shim.patch = lambda: monkeypatch.setattr(sqlite3, "connect", connect)  # for a function that imports sqlite3 itself
    yield shim
    for connection in opened:
        sqlite3.Connection.close(connection)


def _door(connection):
    """What a text run on ``connection`` gets when it asks for a library."""
    with pytest.raises(sqlite3.OperationalError) as caught:
        connection.execute("SELECT load_extension('fm_no_such_library')")
    return str(caught.value)


SHUT = "not authorized"  # left open, sqlite went looking for the file: "fm_no_such_library.so: cannot open ..."


@with_extension_loading
@pytest.mark.parametrize("relative, name", CONNECTORS)
def test_a_connection_with_spatialite_loaded_loads_nothing_else(sqlite, tmp_path, relative, name):
    connect = _function(relative, name, sqlite3=sqlite)
    connection = connect(str(tmp_path / "layer.sqlite"))
    assert connection is sqlite.opened[0]
    assert _door(connection) == SHUT
    assert connection.execute("SELECT 1").fetchone() == (1,)  # and it still works


@with_extension_loading
@pytest.mark.parametrize("relative, name", CONNECTORS)
def test_a_connection_that_could_not_load_spatialite_is_shut_too(sqlite, tmp_path, relative, name):
    sqlite.Connection.loads = False
    connect = _function(relative, name, sqlite3=sqlite)
    try:
        connect(str(tmp_path / "layer.sqlite"))  # the two central ones raise, the two fallbacks go on without
    except sqlite3.OperationalError:
        pass
    assert _door(sqlite.opened[0]) == SHUT


@with_extension_loading
@pytest.mark.parametrize("loads", [True, False])
def test_the_cleanup_of_temp_tables_shuts_it(sqlite, tmp_path, loads):
    from infrastructure.database.temp_objects import _load_spatialite
    sqlite.Connection.loads = loads
    connection = sqlite.connect(str(tmp_path / "layer.gpkg"))
    assert _load_spatialite(connection) is loads
    assert _door(connection) == SHUT


def test_the_cleanup_of_temp_tables_survives_a_connection_without_extensions():
    from infrastructure.database.temp_objects import _load_spatialite

    class Bare:
        def enable_load_extension(self, flag):
            raise AttributeError("built without")

    assert _load_spatialite(Bare()) is False


@with_extension_loading
@pytest.mark.parametrize("loads", [True, False])
def test_the_query_of_a_temp_table_cannot_load_a_library(sqlite, tmp_path, loads):
    from infrastructure.database.sql_utils import create_temp_spatialite_table
    sqlite.Connection.loads = loads
    path = str(tmp_path / "layer.sqlite")
    setup = sqlite.real_connect(path)
    setup.execute("CREATE TABLE roads (fid INTEGER PRIMARY KEY, name TEXT)")
    setup.execute("INSERT INTO roads VALUES (1, 'a'), (2, 'b')")
    setup.commit()
    setup.close()
    sqlite.patch()
    created = create_temp_spatialite_table(
        path, "fm_temp_ab12cd34_roads", "SELECT fid FROM roads WHERE load_extension('fm_no_such_library') IS NULL")
    assert created is False  # refused either way: what tells is the door, shut before the query ran
    assert _door(sqlite.opened[-1]) == SHUT
    if loads:  # a plain query still makes its table
        assert create_temp_spatialite_table(path, "fm_temp_ab12cd34_roads", "SELECT fid FROM roads WHERE fid > 1")
        check = sqlite.real_connect(path)
        assert check.execute('SELECT fid FROM "fm_temp_ab12cd34_roads"').fetchall() == [(2,)]
        check.close()


def _doors(tree):
    """The calls of ``.enable_load_extension(...)`` in ``tree``."""
    return [node for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "enable_load_extension"]


def _calls(function, flag):
    return [node.lineno for node in _doors(function) if len(node.args) == 1 and not node.keywords
            and isinstance(node.args[0], ast.Constant) and node.args[0].value is flag]


def test_every_function_that_opens_extension_loading_shuts_it():
    """A reading of the sources, which follows no path: the tests above say what each of the six really does."""
    opened, left_open, other_spelling = [], [], []
    tops = [top for top in sorted(ROOT.iterdir())
            if top.is_dir() and top.name not in NOT_PRODUCT and not top.name.startswith(".")]
    files = [path for top in tops for path in sorted(top.rglob("*.py"))
             if not NOT_PRODUCT.intersection(path.relative_to(ROOT).parts)] + sorted(ROOT.glob("*.py"))
    for path in files:
        source = path.read_text(encoding="utf-8")
        if "enable_load_extension" not in source:
            continue
        tree = ast.parse(source)
        if len(_doors(tree)) != sum(len(_calls(tree, flag)) for flag in (True, False)):
            other_spelling.append(str(path.relative_to(ROOT)))  # a variable, a 1: this test could not follow it
        for function in ast.walk(tree):
            if isinstance(function, ast.FunctionDef) and _calls(function, True):
                inner = [node for node in ast.walk(function) if isinstance(node, ast.FunctionDef) and node is not function
                         and _calls(node, True)]
                if inner:
                    continue  # counted with the function that really opens it
                where = f"{path.relative_to(ROOT)}:{function.name}"
                opened.append(where)
                if not _calls(function, False):
                    left_open.append(where)
    assert left_open == []
    assert other_spelling == []
    assert len(opened) == 6  # the six known places: a seventh is read before this number moves
