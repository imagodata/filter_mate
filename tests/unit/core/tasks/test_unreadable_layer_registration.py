# -*- coding: utf-8 -*-
"""
2026-12-27, 2026-12-28: a layer costs itself alone when it is registered.

A GeoPackage SQLite cannot read (another program holds it, its ``gpkg_geometry_columns`` is missing), the database
of FilterMate held by another window, a PostgreSQL layer refused (``virtual_id``): each ended the task, whose
``except`` named ``RuntimeError`` only. The layers after it had no controls, and none had when nothing was
registered yet. The real ``LayersManagementEngineTask`` runs here from ``run()`` to ``finished()``, on real SQLite
files; only the reading of a layer's key and form, and the main thread, are stand-ins.
"""
import ast
import __future__
import importlib.util
import logging
import sqlite3
import sys
import time
import types
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from tests.unit.core.tasks.test_point_cloud_registration_guards import _ROOT, task_mod

pytestmark = pytest.mark.unit

_ROOT_FOLDER = Path(__file__).resolve().parents[4]
_UTILS = _ROOT_FOLDER / "infrastructure" / "utils"


def _alone(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_type_utils = _alone("fm_type_utils_alone", _UTILS / "type_utils.py")
_organizer = _alone("fm_layer_organizer_alone", _ROOT_FOLDER / "core" / "services" / "layer_organizer.py")
_settings = _alone("fm_layer_settings_alone", _ROOT_FOLDER / "core" / "domain" / "project_layer_settings.py")


def _retries():
    """The real sqlite_execute_with_retry, without its pauses (its module imports the configuration)."""
    tree = ast.parse((_UTILS / "task_utils.py").read_text(encoding="utf-8"))
    nodes = [node for node in tree.body if getattr(node, "name", "") == "sqlite_execute_with_retry" or (
        isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "").startswith("SQLITE_"))]
    scope = {"sqlite3": sqlite3, "logger": logging.getLogger("fm_retries_test"), "Union": object, "Any": object, "Callable": object,
             "time": MagicMock(time=time.time, sleep=lambda seconds: None)}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "task_utils.py", "exec", flags=__future__.annotations.compiler_flag), scope)
    return scope["sqlite_execute_with_retry"]


_ROWS = ("CREATE TABLE fm_project_layers_properties (id TEXT PRIMARY KEY, _updated_at DATETIME NOT NULL,"
         " fk_project TEXT NOT NULL, layer_id TEXT NOT NULL, meta_type TEXT NOT NULL, meta_key TEXT NOT NULL,"
         " meta_value TEXT NOT NULL, UNIQUE(fk_project, layer_id, meta_type, meta_key) ON CONFLICT REPLACE)")


def _layer(name, source=None, provider="ogr"):
    layer = MagicMock()
    layer.id.return_value = layer.name.return_value = name
    layer.providerType.return_value = provider
    layer.source.return_value = source or f"/data/{name}.shp"
    layer.isSpatial.return_value = True
    layer.dataProvider.return_value.geometryColumnName.return_value = ""  # QGIS before 3.42 has no such method
    layer.sourceCrs.return_value.authid.return_value = "EPSG:2154"
    layer.geometryColumn.side_effect = AttributeError  # QgsVectorLayer has none
    return layer


def _geopackage(folder, name, column="shape", metadata=True):
    path = folder / f"{name}.gpkg"
    with closing(sqlite3.connect(str(path))) as conn:
        conn.execute(f"CREATE TABLE {name} (fid INTEGER PRIMARY KEY, {column} BLOB)")
        if metadata:
            conn.execute("CREATE TABLE gpkg_geometry_columns (table_name TEXT, column_name TEXT)")
            conn.execute("INSERT INTO gpkg_geometry_columns VALUES (?, ?)", (name, column))
        conn.commit()
    return path, _layer(name, f"{path}|layername={name}")


@contextmanager
def _held(path):
    """Another program holds the file: nobody else reads it nor writes in it."""
    with closing(sqlite3.connect(str(path), isolation_level=None)) as other:
        other.execute("BEGIN EXCLUSIVE")
        yield


@contextmanager
def _writing(path):
    """Another window writes in the file: it can be read, not written."""
    with closing(sqlite3.connect(str(path), isolation_level=None)) as other:
        other.execute("BEGIN IMMEDIATE")
        yield


class _World:
    """The database of FilterMate, the message bar, and the connections the tasks open."""

    def __init__(self, folder):
        self.path, self.bar, self.waits, self.files = folder / "filterMate_db.sqlite", MagicMock(), [], []
        with closing(sqlite3.connect(str(self.path))) as conn:
            conn.execute(_ROWS)
            conn.commit()

    def task(self, *layers, known=None):
        task = task_mod.LayersManagementEngineTask.__new__(task_mod.LayersManagementEngineTask)
        task.task_action, task.exception, task.settings_to_ask = "add_layers", None, {}
        task.task_parameters = {"task": {
            "config_data": {"CURRENT_PROJECT": {"OPTIONS": {"LAYERS": {"LAYER_PROPERTIES_COUNT": 1}}}},
            "db_file_path": str(self.path), "project_uuid": "p-1", "layers": list(layers),
            "project_layers": dict(known or {}), "reset_all_layers_variables_flag": False}}
        task.changed_layer_ids, task._deferred_layer_variables, task._deferred_warnings = [], [], []
        task._layer_properties_count, task._unread_geopackages = None, set()
        task.setProgress, task.isCanceled, task.tr = lambda value: None, lambda: False, lambda text: text
        task.return_typped_value = _type_utils.return_typed_value
        task.search_primary_key_from_layer = lambda layer: ("fid", 0, "integer", True)
        task._migrate_unreliable_primary_key = lambda *args: None

        def built(layer, key):
            schema, column = task._detect_layer_metadata(layer, "spatialite")
            return {"infos": {"layer_name": layer.name(), "primary_key_name": key[0], "layer_schema": schema,
                              "layer_geometry_field": column, "layer_table_name": layer.name(),
                              "layer_provider_type": "spatialite", "layer_geometry_type": "GeometryType.Point"},
                    "exploring": {"is_linking": False}, "filtering": {"has_buffer_value": False}}
        task._build_new_layer_properties = built
        return task

    def done(self, *layers, known=None):
        """The task as QGIS plays it: run() by the worker, then finished()."""
        task = self.task(*layers, known=known)
        task.finished(task.run())
        return task

    def rows(self, layer_id, key="layer_geometry_field"):
        with closing(sqlite3.connect(str(self.path))) as conn:
            return [row[0] for row in conn.execute(
                "SELECT meta_value FROM fm_project_layers_properties WHERE layer_id = ? AND meta_key = ?", (layer_id, key))]

    @property
    def told(self):
        return [call.args[1] for call in self.bar.pushMessage.call_args_list]


@pytest.fixture
def world(monkeypatch, tmp_path):
    made = _World(tmp_path)

    class Held(sqlite3.Connection):
        """Without the second a held database is waited for."""

        def execute(self, sql, *args):
            return super().execute(sql.replace("busy_timeout=1000", "busy_timeout=1"), *args)

    @contextmanager
    def connect(path, timeout=60.0):
        made.waits.append(timeout)
        conn = sqlite3.connect(path, timeout=0.001, isolation_level=None, factory=Held)
        try:
            yield conn
        finally:
            conn.close()

    class Opened(sqlite3.Connection):
        closed = False

        def close(self):
            self.closed = True
            super().close()
    plain = sqlite3.connect

    def opened(path, *args, **kwargs):
        if str(path).startswith("file:"):
            made.files.append(plain(path, *args, **dict(kwargs, factory=Opened, timeout=0.001)))
            return made.files[-1]
        return plain(path, *args, **kwargs)
    monkeypatch.setattr(sqlite3, "connect", opened)
    for name in ("", ".core", ".core.tasks", ".core.domain"):
        package = types.ModuleType(f"{_ROOT}{name}")
        package.__path__ = []
        monkeypatch.setitem(sys.modules, f"{_ROOT}{name}", package)
    monkeypatch.setitem(sys.modules, f"{_ROOT}.core.domain.project_layer_settings", _settings)
    uri = MagicMock()
    uri.return_value.table.return_value = uri.return_value.geometryColumn.return_value = ""
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsDataSourceUri", uri, raising=False)
    for name, value in (("safe_spatialite_connect", connect), ("iface", MagicMock(messageBar=lambda: made.bar)),
                        ("sqlite_execute_with_retry", _retries()), ("QTimer", MagicMock()),
                        ("get_filterable_layer_types", lambda: (MagicMock,)), ("is_point_cloud_layer", lambda layer: False),
                        ("is_raster_layer", lambda layer: False), ("QgsVectorLayer", MagicMock), ("safe_emit", MagicMock()),
                        ("MESSAGE_TASKS_CATEGORIES", {"add_layers": "ManageLayers"})):
        monkeypatch.setattr(task_mod, name, value)
    monkeypatch.setattr(task_mod.LayersManagementEngineTask, "_told", set(), raising=False)
    return made


class TestALayerCostsItselfAlone:

    def test_a_layer_refused_leaves_the_others_and_is_told_once(self, world):
        with closing(sqlite3.connect(str(world.path))) as conn:  # a PostgreSQL layer an old version registered
            conn.execute("INSERT INTO fm_project_layers_properties VALUES"
                         " ('v2-1', datetime(), 'p-1', 'bad', 'infos', 'primary_key_name', 'virtual_id')")
            conn.commit()
        task = world.done(_layer("a"), _layer("bad", provider="postgres"), _layer("c"))
        assert task.exception is None and sorted(task.project_layers) == ["a", "c"]
        assert task.changed_layer_ids == ["a", "c"]
        assert not [entry for entry in task._deferred_layer_variables if entry[0] == "bad"]
        task_mod.safe_emit.assert_called_once()
        assert len(world.told) == 1 and "FilterMate: bad." in world.told[0] and "virtual_id" in world.told[0]
        assert "left out by an error: 1 ('bad')" in task._layers_report()

    @pytest.mark.parametrize("error", [ValueError("x"), KeyError("x"), TypeError("x"), sqlite3.InterfaceError("x"),
                                       RuntimeError("x"), OSError("x")])
    def test_whatever_the_error_is(self, world, error):
        task = world.task(_layer("a"), _layer("bad"), _layer("c"))
        register = task.add_project_layer
        task.add_project_layer = lambda layer: register(layer) if layer.name() != "bad" else MagicMock(side_effect=error)()
        assert task.run() is True and sorted(task.project_layers) == ["a", "c"]

    def test_alone_and_refused_for_good_it_gives_its_results(self, world):
        """The app starts a failed task again as long as nothing is registered: not for what no try can change."""
        task = world.task(_layer("bad"))
        task.add_project_layer = MagicMock(side_effect=ValueError("virtual_id"))
        assert task.run() is True and task.exception is None and task.project_layers == {}

    def test_an_error_that_may_pass_is_the_error_of_the_task_and_is_told_once(self, world):
        with _held(world.path):
            for _try in range(4):
                task = world.done(_layer("a"), _layer("b"))
                assert isinstance(task.exception, sqlite3.OperationalError) and task.project_layers == {}
        assert len(world.told) == 1 and "locked" in world.told[0]
        assert sorted(world.done(_layer("a"), _layer("b")).project_layers) == ["a", "b"]  # let go: registered
        with _held(world.path):
            world.done(_layer("a"))
        assert len(world.told) == 2  # another time: told again


class TestTheDatabaseOfFilterMateHeldByAnother:

    def test_the_layers_it_cannot_take_are_known_for_the_session(self, world):
        with _writing(world.path):
            task = world.done(_layer("a"), _layer("b"), _layer("c"))
        assert task.exception is None and sorted(task.project_layers) == ["a", "b", "c"]
        assert world.rows("a") == [] and world.told == []
        assert "known for this session only" in task._layers_report()

    def test_it_is_waited_for_once(self, world):
        with _writing(world.path):
            world.done(_layer("a"), _layer("b"), _layer("c"))
        # The check of run(), the read and the write of the first layer: 60 s at most. Then 1 s each.
        assert world.waits[:3] == [60.0] * 3 and set(world.waits[3:]) == {1.0}
        assert len(world.waits) <= 3 + 10 + 4  # the tries of the first write, then one read and one write a layer

    def test_a_known_layer_it_cannot_give_is_left_out_never_made_again_from_the_defaults(self, world):
        world.done(_layer("a"))
        with _held(world.path):
            task = world.done(_layer("a"), known={"z": {"infos": {}}})
        assert list(task.project_layers) == ["z"] and task._deferred_layer_variables == []
        assert len(world.told) == 1 and "FilterMate: a." in world.told[0]

    def test_a_layer_it_never_took_is_whole_at_the_next_opening_with_the_settings_of_the_panel(self, world):
        with _writing(world.path):
            world.done(_layer("a"))
        with closing(sqlite3.connect(str(world.path))) as conn:  # the panel, once the database is let go
            conn.execute("INSERT INTO fm_project_layers_properties VALUES"
                         " ('v2-1', datetime(), 'p-1', 'a', 'exploring', 'is_linking', 'True')")
            conn.commit()
        props = world.done(_layer("a")).project_layers["a"]
        assert props["infos"]["primary_key_name"] == "fid" and props["exploring"]["is_linking"] is True
        assert world.rows("a", "primary_key_name") == ["fid"]

    @pytest.mark.parametrize("stored, provider, column", [
        ({"geometry_field": "geom"}, "ogr", ""), ({"layer_geometry_field": "geom"}, "ogr", "the_geom")])
    def test_what_is_corrected_is_kept_in_memory(self, world, stored, provider, column):
        with closing(sqlite3.connect(str(world.path))) as conn:
            for key, value in dict(stored, primary_key_name="fid", layer_name="a").items():
                conn.execute("INSERT INTO fm_project_layers_properties VALUES (?, datetime(), 'p-1', 'a', 'infos', ?, ?)",
                             (f"v2-{key}", key, value))
            conn.commit()
        layer = _layer("a")
        layer.dataProvider.return_value.geometryColumnName.return_value = column
        with _writing(world.path):
            task = world.done(layer)
        infos = task.project_layers["a"]["infos"]
        assert infos["layer_geometry_field"] == (column or "geom") and "geometry_field" not in infos

    def test_a_layer_with_nothing_to_migrate_is_written_once(self, world):
        """The UPDATE of the old name of the column ran three times for each known layer, at each opening."""
        world.done(_layer("a"))
        world.waits.clear()
        world.done(_layer("a"))
        assert len(world.waits) == 3  # the check of run(), the read, the write


class TestAGeopackageThatCannotBeRead:

    def test_the_column_is_read_and_the_file_closed(self, world, tmp_path):
        _path, layer = _geopackage(tmp_path, "good")
        assert world.done(layer).project_layers["good"]["infos"]["layer_geometry_field"] == "shape"
        assert [conn.closed for conn in world.files] == [True] and world.told == []

    @pytest.mark.parametrize("kind", ["held", "bare", "text"])
    def test_no_name_nobody_read_is_kept(self, world, tmp_path, kind):
        path, layer = _geopackage(tmp_path, "roads", metadata=kind != "bare")
        if kind == "text":
            path.write_text("not a database, whatever its name says " * 40, encoding="utf-8")
        before, after = _geopackage(tmp_path, "before")[1], _geopackage(tmp_path, "after")[1]
        task = world.task(before, layer, after)
        if kind == "held":
            with _held(path):
                assert task.run() is True
        else:
            assert task.run() is True
        columns = {key: value["infos"]["layer_geometry_field"] for key, value in task.project_layers.items()}
        assert columns == {"before": "shape", "roads": "NULL", "after": "shape"}
        assert world.rows("roads") == ["NULL"]
        assert ("roads", "filterMate_infos_layer_geometry_field", "NULL") in task._deferred_layer_variables
        assert [conn.closed for conn in world.files] == [True] * 3

    def test_a_file_is_asked_and_told_once_whatever_its_layers_are(self, world, tmp_path):
        path, _first = _geopackage(tmp_path, "roads")
        with _held(path):
            task = world.done(*(_layer(name, f"{path}|layername={name}") for name in ("roads", "paths", "lanes")))
        assert len(task.project_layers) == 3 and len(world.files) == 1
        assert len(world.told) == 1 and "'roads.gpkg'" in world.told[0]

    def test_the_next_opening_reads_it_and_keeps_it(self, world, tmp_path):
        path, layer = _geopackage(tmp_path, "roads")
        with _held(path):
            world.done(layer)
        task = world.task(layer)
        assert task.run() is True
        assert task.project_layers["roads"]["infos"]["layer_geometry_field"] == "shape"
        assert world.rows("roads") == ["shape"]
        assert ("roads", "filterMate_infos_layer_geometry_field", "shape") in task._deferred_layer_variables

    def test_a_filter_reads_it_and_leaves_what_is_stored(self, world, tmp_path):
        path, layer = _geopackage(tmp_path, "roads")
        infos = {"layer_id": "roads", "layer_name": "roads", "layer_provider_type": "spatialite", "layer_geometry_field": "NULL"}
        project = MagicMock()
        project.mapLayer.return_value = layer
        context = _organizer.LayerOrganizationContext("filter", {"task": {"layers": [infos]}}, project)

        def column():
            [[_layer_found, props]] = _organizer.LayerOrganizer(log_to_qgis=False).organize(context).layers_by_provider["spatialite"]
            return props["layer_geometry_field"]
        with _held(path):
            assert column() == "geom"  # for this filter only
        assert column() == "shape" and infos["layer_geometry_field"] == "NULL"

    def test_a_spatialite_file_keeps_its_usual_column(self, world, tmp_path):
        layer = _layer("a", f"{tmp_path / 'a.sqlite'}|layername=a")
        assert world.done(layer).project_layers["a"]["infos"]["layer_geometry_field"] == "geometry"
        assert world.files == []
