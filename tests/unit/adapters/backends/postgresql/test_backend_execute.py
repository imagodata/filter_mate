# -*- coding: utf-8 -*-
"""
Regression tests for PostgreSQLBackend._execute_direct.

History:
    Audit 2026-04-23 (C1) found the direct-execution query template was a
    triple-quoted string without the `f` prefix, so `{pk_column}`, `{table_name}`
    and `{expression.sql}` were sent as literal text to PostgreSQL. The path is
    reachable whenever _should_use_mv() returns False (MV disabled or dataset
    below threshold), but no test exercised it.

These tests protect against regression of that format-string bug and of the
two `_get_table_name` / `_get_pk_column` calls whose return values were
previously discarded.
"""
import importlib.util
import os
import sys
import types
from unittest.mock import MagicMock

import pytest


ROOT = "filter_mate"


def _install_module_stubs():
    """Register minimal stubs for the imports backend.py performs at module load.

    Returns what the names of the core held before: they are put back once the backend is loaded.
    """
    if ROOT not in sys.modules:
        pkg = types.ModuleType(ROOT)
        pkg.__path__ = []
        pkg.__package__ = ROOT
        sys.modules[ROOT] = pkg

    # Stub the core and sibling modules that backend.py imports.
    stub_paths = [
        f"{ROOT}.core",
        f"{ROOT}.core.ports",
        f"{ROOT}.filtermate_core.ports.backend_port",
        f"{ROOT}.core.domain",
        f"{ROOT}.filtermate_core.domain.filter_expression",
        f"{ROOT}.filtermate_core.domain.filter_result",
        f"{ROOT}.filtermate_core.domain.layer_info",
        f"{ROOT}.adapters",
        f"{ROOT}.adapters.backends",
        f"{ROOT}.adapters.backends.postgresql",
        f"{ROOT}.adapters.backends.postgresql.mv_manager",
        f"{ROOT}.filtermate_core.sql.postgresql.optimizer",
        f"{ROOT}.adapters.backends.postgresql.cleanup",
    ]
    core_before = {name: sys.modules.get(name) for name in stub_paths if name.startswith(f"{ROOT}.filtermate_core.")}
    for name in stub_paths:
        if name in core_before:
            sys.modules[name] = MagicMock()  # never the module of the core itself: the names set below would land in it
        else:
            sys.modules.setdefault(name, MagicMock())

    # Names imported by `from X import Y` must exist as attributes on the stubs.
    sys.modules[f"{ROOT}.filtermate_core.ports.backend_port"].BackendPort = object
    sys.modules[f"{ROOT}.filtermate_core.ports.backend_port"].BackendInfo = MagicMock
    sys.modules[f"{ROOT}.filtermate_core.ports.backend_port"].BackendCapability = MagicMock
    sys.modules[f"{ROOT}.filtermate_core.domain.filter_expression"].FilterExpression = MagicMock
    sys.modules[f"{ROOT}.filtermate_core.domain.filter_expression"].ProviderType = MagicMock
    sys.modules[f"{ROOT}.filtermate_core.domain.filter_result"].FilterResult = MagicMock
    sys.modules[f"{ROOT}.filtermate_core.domain.layer_info"].LayerInfo = MagicMock
    sys.modules[f"{ROOT}.adapters.backends.postgresql.mv_manager"].MaterializedViewManager = MagicMock
    sys.modules[f"{ROOT}.adapters.backends.postgresql.mv_manager"].MVConfig = MagicMock
    sys.modules[f"{ROOT}.adapters.backends.postgresql.mv_manager"].create_mv_manager = MagicMock()
    sys.modules[f"{ROOT}.filtermate_core.sql.postgresql.optimizer"].QueryOptimizer = MagicMock
    sys.modules[f"{ROOT}.filtermate_core.sql.postgresql.optimizer"].create_optimizer = MagicMock()
    sys.modules[f"{ROOT}.adapters.backends.postgresql.cleanup"].create_cleanup_service = MagicMock()
    return core_before


_core_before = _install_module_stubs()


# sql_safety.py for real — it has zero deps and the backend imports it when it runs to validate
# WHERE clauses (S2). Under the name the backend asks for first, so that the SqlInjectionAttempt of
# the tests below is the class the backend raises: the module already loaded under that name, else its file
# (a second copy would give the modules loaded before and after this file two SqlInjectionAttempt).
_sql_safety_name = f"{ROOT}.filtermate_core.sql.postgresql.sql_safety"
_sql_safety_mod = sys.modules.get(_sql_safety_name)
if not isinstance(_sql_safety_mod, types.ModuleType) or not hasattr(_sql_safety_mod, "validate_where_clause"):
    _sql_safety_path = os.path.normpath(os.path.join(
        os.path.dirname(__file__),
        "..", "..", "..", "..", "..",
        "filtermate_core", "sql", "postgresql", "sql_safety.py",
    ))
    _sql_safety_spec = importlib.util.spec_from_file_location(_sql_safety_name, _sql_safety_path)
    _sql_safety_mod = importlib.util.module_from_spec(_sql_safety_spec)
    _sql_safety_mod.__package__ = f"{ROOT}.filtermate_core.sql.postgresql"
    sys.modules[_sql_safety_name] = _sql_safety_mod
    _sql_safety_spec.loader.exec_module(_sql_safety_mod)


_backend_path = os.path.normpath(os.path.join(
    os.path.dirname(__file__),
    "..", "..", "..", "..", "..",
    "adapters", "backends", "postgresql", "backend.py",
))

_spec = importlib.util.spec_from_file_location(
    f"{ROOT}.adapters.backends.postgresql.backend",
    _backend_path,
)
_mod = importlib.util.module_from_spec(_spec)
_mod.__package__ = f"{ROOT}.adapters.backends.postgresql"
sys.modules[_mod.__name__] = _mod
_spec.loader.exec_module(_mod)

PostgreSQLBackend = _mod.PostgreSQLBackend


# The stand-ins of the core were for this load. Left in sys.modules they would be, for every module loaded after
# this file under the same root package, the core itself: its own modules import each other by these names.
for _name, _module in _core_before.items():
    if _module is None:
        sys.modules.pop(_name, None)
    else:
        sys.modules[_name] = _module


@pytest.fixture
def backend():
    """Instantiate without running __init__ (skips MV manager / optimizer setup)."""
    return object.__new__(PostgreSQLBackend)


@pytest.fixture
def layer_info():
    info = MagicMock()
    info.source_path = "dbname=test user=x table=public.mytable"
    info.table_name = "mytable"
    info.schema_name = "public"
    info.pk_attr = "id"
    info.geometry_column = "geom"
    return info


@pytest.fixture
def expression():
    expr = MagicMock()
    expr.sql = "status = 'active'"
    return expr


@pytest.fixture
def connection():
    conn = MagicMock()
    cursor = MagicMock()
    cursor.fetchall.return_value = [(1,), (2,), (3,)]
    conn.cursor.return_value = cursor
    return conn


class TestExecuteDirectQueryTemplate:
    """Regression guards for C1 (audit 2026-04-23): broken f-string in _execute_direct."""

    def test_query_has_substituted_pk_column(self, backend, expression, layer_info, connection):
        backend._execute_direct(expression, layer_info, connection)
        query = connection.cursor.return_value.execute.call_args[0][0]

        assert "{pk_column}" not in query, (
            "REGRESSION C1: _execute_direct sent a literal '{pk_column}' placeholder "
            "to PostgreSQL. The query template must be an f-string."
        )
        assert '"id"' in query, "Expected quoted pk column 'id' in query"

    def test_query_has_substituted_table_name(self, backend, expression, layer_info, connection):
        backend._execute_direct(expression, layer_info, connection)
        query = connection.cursor.return_value.execute.call_args[0][0]

        assert "{table_name}" not in query, (
            "REGRESSION C1: _execute_direct sent a literal '{table_name}' placeholder"
        )
        assert "public.mytable" in query or '"mytable"' in query

    def test_query_has_substituted_expression(self, backend, expression, layer_info, connection):
        backend._execute_direct(expression, layer_info, connection)
        query = connection.cursor.return_value.execute.call_args[0][0]

        assert "{expression.sql}" not in query, (
            "REGRESSION C1: _execute_direct sent a literal '{expression.sql}' placeholder"
        )
        assert "status = 'active'" in query

    def test_returns_feature_ids_from_cursor(self, backend, expression, layer_info, connection):
        result = backend._execute_direct(expression, layer_info, connection)
        assert result == [1, 2, 3]

    def test_raises_on_cursor_execute_failure(self, backend, expression, layer_info, connection):
        connection.cursor.return_value.execute.side_effect = RuntimeError("syntax error")
        with pytest.raises(RuntimeError, match="syntax error"):
            backend._execute_direct(expression, layer_info, connection)


class TestSqlInjectionGuards:
    """S2 (audit 2026-04-29): defense-in-depth on _execute_direct / _execute_with_mv.

    Even if the upstream sanitizer leaks a malicious payload, sql_safety must
    refuse before cursor.execute() so chained statements / DDL / escalation
    functions cannot reach the database.
    """

    SqlInjectionAttempt = _sql_safety_mod.SqlInjectionAttempt

    @pytest.mark.parametrize(
        "payload",
        [
            "1=1; DROP TABLE users",
            "NOT(1=1); DELETE FROM y",
            '"x" = 1 -- AND "secret" = \'x\'',
            '"x" = 1 OR pg_sleep(10) IS NULL',
            '"x" = pg_read_file(\'/etc/passwd\')',
            "1=1 UNION ALL SELECT lo_import('/etc/shadow')",
        ],
    )
    def test_execute_direct_rejects_payload(
        self, backend, expression, layer_info, connection, payload
    ):
        expression.sql = payload
        with pytest.raises(self.SqlInjectionAttempt):
            backend._execute_direct(expression, layer_info, connection)
        # The cursor must NOT have been touched.
        connection.cursor.return_value.execute.assert_not_called()

    @pytest.mark.parametrize(
        "payload",
        [
            "1=1; DROP TABLE users",
            "NOT(pg_sleep(10) IS NULL)",
        ],
    )
    def test_execute_with_mv_rejects_payload(
        self, backend, expression, layer_info, connection, payload
    ):
        # _execute_with_mv calls into _mv_manager; assigning a bare MagicMock
        # is enough — the validator should fire before any MV interaction.
        backend._mv_manager = MagicMock()
        expression.sql = payload
        with pytest.raises(self.SqlInjectionAttempt):
            backend._execute_with_mv(expression, layer_info, connection)
        backend._mv_manager.create_mv.assert_not_called()

    def test_execute_direct_rejects_malformed_pk_column(
        self, backend, expression, layer_info, connection
    ):
        # Tampered LayerInfo with a hostile pk_attr — the identifier shape
        # check must catch it before f-string concatenation.
        layer_info.pk_attr = 'id"; DROP TABLE x; --'
        with pytest.raises(self.SqlInjectionAttempt, match="primary key column"):
            backend._execute_direct(expression, layer_info, connection)
        connection.cursor.return_value.execute.assert_not_called()

    def test_legitimate_expression_still_executes(
        self, backend, expression, layer_info, connection
    ):
        # Regression: the validator must not break the happy path.
        expression.sql = '"deleted_at" IS NULL AND "x" > 5'
        backend._execute_direct(expression, layer_info, connection)
        connection.cursor.return_value.execute.assert_called_once()


class TestSourceSelectionKeyLiterals:
    """2026-10-17: the source-selection MV / table run keys through psycopg2 (second-order injection)."""

    def test_text_keys_are_escaped(self, backend):
        assert backend._format_fids_for_sql(["L'Isle-Jourdain", "Auch"]) == "'L''Isle-Jourdain', 'Auch'"

    def test_mixed_keys_are_never_written_raw(self, backend):
        """The first value used to decide: a text key after an integer went in unquoted."""
        assert backend._format_fids_for_sql([1, "1); DROP TABLE x; --"]) == "'1', '1); DROP TABLE x; --'"

    def test_fallback_table_name_hashes_every_key_table_and_session(self, backend, monkeypatch):
        constants = types.ModuleType(f"{ROOT}.infrastructure.constants")
        constants.DEFAULT_TEMP_SCHEMA = "filtermate_temp"
        infrastructure = types.ModuleType(f"{ROOT}.infrastructure")
        infrastructure.__path__ = []
        monkeypatch.setitem(sys.modules, f"{ROOT}.infrastructure", infrastructure)
        monkeypatch.setitem(sys.modules, f"{ROOT}.infrastructure.constants", constants)
        backend._session_id = "session-a"
        conn = MagicMock()
        cursor = conn.cursor.return_value
        keys = list(range(20))

        def table_for(full_table, values, session="session-a"):
            backend._session_id = session
            cursor.reset_mock()
            return backend._create_source_selection_temp_table(
                conn, full_table, "id", "geom", values, backend._format_fids_for_sql(values))

        first = table_for('"public"."communes"', keys)
        assert first.startswith('"filtermate_temp"."fm_temp_src_sel_')
        create_sql = [c.args[0] for c in cursor.execute.call_args_list if "CREATE TABLE" in c.args[0]][0]
        assert 'FROM "public"."communes"' in create_sql, "the source is read schema-qualified"
        assert table_for('"public"."communes"', keys) == first
        assert table_for('"public"."communes"', keys[:10] + [99] * 10) != first, "keys beyond the 10th count"
        assert table_for('"other"."communes"', keys) != first
        assert table_for('"public"."communes"', keys, session="session-b") != first


@pytest.mark.parametrize("method, level", [("_extract_table_info", "warning"), ("_get_table_name", "debug")])
def test_the_log_of_a_source_holds_no_password(backend, layer_info, monkeypatch, method, level):
    """2026-12-28: the source of a layer is logged masked, then cut."""
    source = "dbname='gis' password='ZZsecret9ZZ' table=\"public\".\"t\""
    logged = MagicMock()
    monkeypatch.setattr(_mod, "logger", logged)
    monkeypatch.setattr(_mod, "source_of", lambda layer: source)
    # a source QGIS finds no table in
    uri = MagicMock()
    uri.return_value.table.return_value = uri.return_value.schema.return_value = ""
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsDataSourceUri", uri, raising=False)
    layer_info.source_path = source
    getattr(backend, method)(layer_info)
    said = " ".join(str(call.args[0]) for call in getattr(logged, level).call_args_list)
    assert "password='***'" in said and "ZZsecret9ZZ" not in str(logged.mock_calls)
