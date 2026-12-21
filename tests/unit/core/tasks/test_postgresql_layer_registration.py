# -*- coding: utf-8 -*-
"""
2026-12-21: the task that registers the layers named PostgreSQL ``"postgres"`` (the key of the QGIS provider) while
the detection it asks (``detect_layer_provider_type``) answers ``"postgresql"`` (the name of the backend). None of its
PostgreSQL branches ran: a PostgreSQL layer was stored without its schema, as one FilterMate cannot connect to, and
the message of a filter said « OGR (fallback) » though PostgreSQL filtered.

What is checked here:

* the task takes the names of the backends from where the detection is, and keeps none of its own;
* a PostgreSQL layer is registered with the schema and the geometry column of its source, as filterable, and without
  a connection opened to its database;
* a layer stored before the fix is corrected once, in memory, in its variables and in the database of FilterMate;
* the task creates no index, in the database of the user or through QGIS: the code that did was reached by nothing,
  and is gone.

The real module is loaded as ``test_point_cloud_registration_guards`` loads it (a private package chain of stubs).
"""
import ast
import sys
import types
from unittest.mock import MagicMock

import pytest

from filtermate_core.domain import layer_facts
from infrastructure.constants import PROVIDER_OGR, PROVIDER_POSTGRES, get_provider_name
from tests.unit.core.tasks.test_point_cloud_registration_guards import _ROOT, _TASK, _load_task_module, _module

task_mod = _load_task_module()  # its own copy: what is patched here stays here


def _pg_layer(schema="reseau", geometry="geometrie", layer_id="pg-1"):
    layer = MagicMock()
    layer.id.return_value = layer_id
    layer.name.return_value = "Cables"
    layer.isSpatial.return_value = True
    layer.providerType.return_value = "postgres"
    layer.source.return_value = f"dbname='sig' schema={schema} geom={geometry} table=cables"
    layer.sourceCrs.return_value.authid.return_value = "EPSG:2154"
    return layer


@pytest.fixture
def uri(monkeypatch):
    """``qgis.core.QgsDataSourceUri(source)`` reads the schema and the geometry column of the fake source."""
    def make(source):
        words = dict(word.split("=", 1) for word in source.split() if "=" in word)
        obj = MagicMock()
        obj.schema.return_value = words.get("schema", "")
        obj.geometryColumn.return_value = words.get("geom", "")
        return obj

    monkeypatch.setattr(sys.modules["qgis.core"], "QgsDataSourceUri", make, raising=False)


@pytest.fixture
def domain(monkeypatch):
    """What ``_build_new_layer_properties`` imports when it runs."""
    for name in (_ROOT, f"{_ROOT}.core", f"{_ROOT}.core.domain"):
        monkeypatch.setitem(sys.modules, name, _module(name))
    monkeypatch.setitem(sys.modules, f"{_ROOT}.core.domain.exploring_tools",
                        _module(f"{_ROOT}.core.domain.exploring_tools", selects_by_default=lambda config: False))


def _task():
    cls = task_mod.LayersManagementEngineTask
    task = cls.__new__(cls)
    task.CONFIG_DATA = {"CURRENT_PROJECT": {"OPTIONS": {"LAYERS": {}}}}
    task.project_uuid = "p-1"
    task._deferred_layer_variables = []
    task.sql = []
    template = cls.__init__.__code__.co_consts
    # The templates of the properties, as __init__ writes them (QgsTask is not there to build the task whole)
    task.json_template_layer_infos = next(text for text in template if isinstance(text, str)
                                          and text.startswith('{"layer_geometry_type"'))
    task.json_template_layer_exploring = next(text for text in template if isinstance(text, str)
                                              and text.startswith('{"is_changing_all_layer_properties"'))
    task.json_template_layer_filtering = next(text for text in template if isinstance(text, str)
                                              and text.startswith('{"has_layers_to_filter"'))

    class _Cursor:
        def execute(self, sql, params=()):
            task.sql.append((" ".join(sql.split()), params))

        def close(self):
            pass

    class _Conn:
        def cursor(self):
            return _Cursor()

        def commit(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    task._safe_spatialite_connect = lambda: _Conn()
    return task


@pytest.fixture
def detected(monkeypatch):
    """The detection answers for a PostgreSQL layer what the plugin calls its backend."""
    name = get_provider_name("postgres")
    monkeypatch.setattr(task_mod, "detect_layer_provider_type", lambda layer: name)
    monkeypatch.setattr(task_mod, "get_source_table_name", lambda layer: "cables")
    monkeypatch.setattr(task_mod, "get_best_display_field", lambda layer: "nom")
    return name


@pytest.mark.unit
class TestTheNameOfPostgresql:

    def test_the_plugin_calls_the_backend_postgresql(self):
        assert get_provider_name("postgres") == PROVIDER_POSTGRES == "postgresql"

    def test_the_task_names_the_backends_as_the_detection_does(self):
        assert task_mod.PROVIDER_POSTGRES == PROVIDER_POSTGRES
        assert task_mod.PROVIDER_OGR == PROVIDER_OGR

    def test_the_task_keeps_no_name_of_its_own(self):
        tree = ast.parse(_TASK.read_text(encoding="utf-8"))
        own = [target.id for node in tree.body if isinstance(node, ast.Assign)
               for target in node.targets if isinstance(target, ast.Name) and target.id.startswith("PROVIDER_")]
        assert own == []


@pytest.mark.unit
class TestAPostgresqlLayerIsRegistered:

    def test_with_the_schema_and_the_geometry_column_of_its_source(self, uri, detected):
        assert _task()._detect_layer_metadata(_pg_layer(), detected) == ("reseau", "geometrie")

    def test_without_a_schema_in_its_source_it_is_in_public(self, uri, detected):
        assert _task()._detect_layer_metadata(_pg_layer(schema=""), detected)[0] == "public"

    def test_as_filterable_and_as_postgresql(self, uri, detected, domain):
        infos = _task()._build_new_layer_properties(_pg_layer(), ("id", 0, "Integer", True))["infos"]
        assert infos["layer_provider_type"] == "postgresql"
        assert infos["postgresql_connection_available"] is True
        assert (infos["layer_schema"], infos["layer_geometry_field"]) == ("reseau", "geometrie")

    def test_without_a_connection_to_its_database(self, uri, detected, domain, monkeypatch):
        """Passed before the fix too, the branch was never reached: it holds the fix of the name to opening none.

        The names patched are no longer in the module (``raising=False``): were one imported again and called,
        the patch would stand in for it and the call be seen.
        """
        connect = MagicMock(return_value=(MagicMock(), MagicMock()))
        monkeypatch.setattr(task_mod, "get_datasource_connexion_from_layer", connect, raising=False)
        monkeypatch.setattr(task_mod, "POSTGRESQL_AVAILABLE", True, raising=False)
        monkeypatch.setattr(task_mod, "PSYCOPG2_AVAILABLE", True, raising=False)
        monkeypatch.setitem(sys.modules, f"{_ROOT}.infrastructure", _module(f"{_ROOT}.infrastructure"))
        monkeypatch.setitem(sys.modules, f"{_ROOT}.infrastructure.database", _module(f"{_ROOT}.infrastructure.database"))
        monkeypatch.setitem(sys.modules, f"{_ROOT}.infrastructure.database.pg_connect",
                            _module(f"{_ROOT}.infrastructure.database.pg_connect",
                                    connection_identity=lambda uri, authcfg: "sig"))
        task = _task()
        task._postgresql_connection_cache = {}
        infos = task._build_new_layer_properties(_pg_layer(), ("id", 0, "Integer", True))["infos"]
        connect.assert_not_called()
        # The key stays, False as it always was: what is stored for a layer keeps its shape
        assert infos["psycopg2_connection_available"] is False

    def test_another_layer_is_not_one_of_postgresql(self, uri, domain, monkeypatch):
        monkeypatch.setattr(task_mod, "detect_layer_provider_type", lambda layer: PROVIDER_OGR)
        monkeypatch.setattr(task_mod, "get_source_table_name", lambda layer: "cables")
        monkeypatch.setattr(task_mod, "get_best_display_field", lambda layer: "nom")
        layer = _pg_layer()
        layer.providerType.return_value = "ogr"
        layer.dataProvider.return_value.geometryColumnName.return_value = "geom"
        infos = _task()._build_new_layer_properties(layer, ("fid", 0, "Integer", True))["infos"]
        assert infos["postgresql_connection_available"] is False


def _stored(**changes):
    infos = {"layer_provider_type": "postgresql", "layer_schema": "NULL", "layer_geometry_field": "geometrie",
             "postgresql_connection_available": False}
    infos.update(changes)
    return infos


def _written(task):
    """{key: value} of what was written in the database of FilterMate, and of what was queued for the layer."""
    in_database = {params[-1]: params[0] for sql, params in task.sql if sql.startswith("UPDATE")}
    queued = {key: value for _id, key, value in task._deferred_layer_variables}
    return in_database, queued


@pytest.mark.unit
class TestALayerStoredBeforeTheFix:

    def test_is_corrected_in_memory_in_its_variables_and_in_the_database(self, uri):
        task, infos = _task(), _stored()
        task._persist_postgresql_facts(infos, _pg_layer())
        assert infos["postgresql_connection_available"] is True and infos["layer_schema"] == "reseau"
        in_database, queued = _written(task)
        assert in_database == {"postgresql_connection_available": "True", "layer_schema": "reseau"}
        assert queued == {"filterMate_infos_postgresql_connection_available": True,
                          "filterMate_infos_layer_schema": "reseau"}
        assert all(params[1:3] == ("p-1", "pg-1") for _sql, params in task.sql)

    def test_is_corrected_once(self, uri):
        task, infos = _task(), _stored()
        task._persist_postgresql_facts(infos, _pg_layer())
        task.sql.clear()
        del task._deferred_layer_variables[:]
        task._persist_postgresql_facts(infos, _pg_layer())
        assert task.sql == [] and task._deferred_layer_variables == []

    def test_a_schema_it_has_is_left_alone(self, uri):
        task, infos = _task(), _stored(layer_schema="ancien", postgresql_connection_available=True)
        task._persist_postgresql_facts(infos, _pg_layer())
        assert infos["layer_schema"] == "ancien" and task.sql == []

    @pytest.mark.parametrize("empty", ["NULL", "None", "", None])
    def test_a_schema_that_is_none_is_read_from_the_source(self, uri, empty):
        task, infos = _task(), _stored(layer_schema=empty, postgresql_connection_available=True)
        task._persist_postgresql_facts(infos, _pg_layer())
        assert infos["layer_schema"] == "reseau"

    def test_a_source_without_a_schema_is_in_public(self, uri):
        task, infos = _task(), _stored(postgresql_connection_available=True)
        task._persist_postgresql_facts(infos, _pg_layer(schema=""))
        assert infos["layer_schema"] == "public"

    def test_a_layer_of_another_provider_is_left_alone(self, uri):
        task, infos = _task(), _stored(layer_provider_type="ogr")
        layer = _pg_layer()
        layer.providerType.return_value = "ogr"
        task._persist_postgresql_facts(infos, layer)
        assert infos == _stored(layer_provider_type="ogr") and task.sql == [] and task._deferred_layer_variables == []

    def test_a_database_that_refuses_keeps_the_correction_in_memory(self, uri):
        task, infos = _task(), _stored()
        task._safe_spatialite_connect = MagicMock(side_effect=OSError("locked"))
        task._persist_postgresql_facts(infos, _pg_layer())
        assert infos["postgresql_connection_available"] is True and infos["layer_schema"] == "reseau"

    def test_the_migration_of_a_known_layer_asks_for_it(self):
        tree = ast.parse(_TASK.read_text(encoding="utf-8"))
        migration = next(node for cls in tree.body if isinstance(cls, ast.ClassDef) for node in cls.body
                         if isinstance(node, ast.FunctionDef) and node.name == "_migrate_legacy_geometry_field")
        called = {node.func.attr for node in ast.walk(migration)
                  if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)}
        assert "_persist_postgresql_facts" in called


@pytest.mark.unit
class TestTheTaskCreatesNoIndex:

    def test_it_writes_no_statement_that_creates_one(self):
        source = _TASK.read_text(encoding="utf-8")
        for words in ("CREATE INDEX", "CREATE UNIQUE INDEX", "ANALYZE ", "createspatialindex"):
            assert words not in source, words

    def test_it_has_none_of_the_methods_that_did(self):
        cls = task_mod.LayersManagementEngineTask
        for name in ("_create_spatial_index", "create_spatial_index_for_postgresql_layer",
                     "_create_postgresql_indexes", "create_spatial_index_for_layer"):
            assert not hasattr(cls, name), name

    def test_it_opens_no_connection_of_its_own_to_postgresql(self):
        """By a plain name, as an attribute (``pg_connect.connect``) or through an import, local ones included."""
        tree = ast.parse(_TASK.read_text(encoding="utf-8"))
        used = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                used.add(node.id)
            elif isinstance(node, ast.Attribute):
                used.add(node.attr)
            elif isinstance(node, ast.ImportFrom):
                used.update((node.module or "").split("."))
                used.update(alias.name for alias in node.names)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    used.update(alias.name.split("."))
        assert not used & {"psycopg2", "psycopg", "get_datasource_connexion_from_layer",
                           "pooled_connection_from_layer", "get_pooled_connection_from_layer", "pg_connect",
                           "connection_pool", "postgresql_support", "get_pool_manager"}


def test_the_layer_facts_read_the_fake_layer():
    """The fake layer above is read as the task reads a layer: by its provider key and its source."""
    layer = _pg_layer()
    assert layer_facts.provider_key_of(layer) == "postgres" and "schema=reseau" in layer_facts.source_of(layer)
    assert isinstance(task_mod, types.ModuleType)
