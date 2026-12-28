# -*- coding: utf-8 -*-
"""
2026-12-27: the end of a session drops its PostgreSQL views and buffer tables, except what something still reads.

``cleanup_postgresql_session_views`` looked for a connection in the layers of the project. QGIS closes the project
before it unloads the plugins, and an entry of ``PROJECT_LAYERS`` holds no layer: no connection, nothing dropped, the
views of every session stayed on the server. The filter tasks now note their databases (temp_objects). Kept: what a
layer of the open project, a project saved during the session or a favorite names.
"""
import ast
import importlib
import json
import sqlite3
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from tests.unit.pg_fakes import FakeConnection, FakePgCatalog

pytestmark = pytest.mark.unit

_ROOT = Path(__file__).resolve().parents[4]
_PKG = "fmtest_session_views_pkg"
SID = "ab12cd34"
OF_THE_SESSION = f"fm_temp_mv_{SID}_zones"
SOURCE_SELECTION = "fm_temp_mv_session_0a349f07_84aa72da2b67"  # named after the backend, not after the session
BUFFERS = f"fm_temp_buf_{SID}_0123456789abcdef0123"
OTHER_SESSION = "fm_temp_mv_99999999_zones"


def _package(name, path=None):
    module = types.ModuleType(name)
    if path is not None:
        module.__path__ = [str(path)]
    sys.modules[name] = module
    return module


class _Layer:
    def __init__(self, subset="", source="dbname='gis' table=\"public\".\"pts\"", gone=False):
        self.subset, self.text, self.gone = subset, source, gone

    def source(self):
        if self.gone:
            raise RuntimeError("wrapped C/C++ object of type QgsVectorLayer has been deleted")
        return self.text

    def subsetString(self):  # noqa: N802 - the QGIS name
        return self.subset


class _Project:
    """QgsProject: its layers and its entries."""

    def __init__(self, *layers, agent=None, **entries):
        self.layers, self.entries, self.agent = layers, entries, dict(agent or {})

    def mapLayers(self):  # noqa: N802 - the QGIS name
        return dict(enumerate(self.layers))

    def _of(self, scope):
        return {"FilterMate": self.entries, "FilterMateAgent": self.agent}.get(scope, {})

    def entryList(self, scope, key):  # noqa: N802 - the QGIS name
        return sorted(self._of(scope)) if key == "" else []

    def readEntry(self, scope, key, default=""):  # noqa: N802 - the QGIS name
        return self._of(scope).get(key, default), key in self._of(scope)


class _Uri:
    """QgsDataSourceUri, as far as the cleanup reads it: the server it names."""

    def __init__(self, name, host):
        self.name, self.server = name, host

    def __str__(self):
        return self.name

    def service(self):
        return ""

    def host(self):
        return self.server

    def port(self):
        return "5432"


def _reads(*names):
    return ' OR '.join(f'EXISTS (SELECT 1 FROM "filter_mate_temp"."{name}")' for name in names)


@pytest.fixture
def session(monkeypatch):
    for name in ("", ".core", ".core.services", ".infrastructure", ".infrastructure.database", ".adapters",
                 ".adapters.backends", ".adapters.backends.postgresql"):
        _package(_PKG + name, _ROOT.joinpath(*name.split(".")[1:]))
    breaker = MagicMock(is_open=False)
    _package(f"{_PKG}.infrastructure.perf_timer").perf_mark_start = lambda name: None
    _package(f"{_PKG}.infrastructure.database.sql_utils").sanitize_sql_identifier = lambda name: name
    resilience = _package(f"{_PKG}.infrastructure.resilience")
    resilience.get_postgresql_breaker, resilience.CircuitOpenError = lambda: breaker, type("Open", (Exception,), {})
    catalog = FakePgCatalog([("matview", "filter_mate_temp", OF_THE_SESSION),
                             ("matview", "filter_mate_temp", SOURCE_SELECTION),
                             ("matview", "filter_mate_temp", OTHER_SESSION),
                             ("table", "public", BUFFERS)])
    opened, attempts = [], []

    def connect(source_uri, authcfg_id=None, layer_name='', connect_timeout=None, max_attempts=None):
        opened.append((source_uri, authcfg_id, connect_timeout, FakeConnection(catalog)))
        attempts.append(max_attempts)
        if str(source_uri).startswith("broken"):
            raise RuntimeError("server closed the connection unexpectedly")
        return opened[-1][-1] if not str(source_uri).startswith("unreachable") else None

    _package(f"{_PKG}.infrastructure.utils").get_connexion_from_uri = connect
    module = importlib.import_module(f"{_PKG}.core.services.layer_lifecycle_service")
    notes = importlib.import_module(f"{_PKG}.infrastructure.database.temp_objects")
    project = types.SimpleNamespace(now=_Project())  # closed
    monkeypatch.setattr(module, "QgsProject", types.SimpleNamespace(instance=lambda: project.now))
    service = module.LayerLifecycleService()

    def end(db_file_path=None, auto_cleanup_enabled=True):
        service.cleanup(session_id=SID, temp_schema="filter_mate_temp", project_layers={}, dockwidget=None,
                        auto_cleanup_enabled=auto_cleanup_enabled, postgresql_available=True, db_file_path=db_file_path)
        return {name for _kind, _schema, name in catalog.objects}

    yield types.SimpleNamespace(end=end, opened=opened, attempts=attempts, project=project, service=service,
                                notes=notes, catalog=catalog, module=module, breaker=breaker, note=lambda source="uri": notes.pg_note_session_objects(
                                    source, (source, None), {SOURCE_SELECTION, OF_THE_SESSION}))
    for key in [key for key in sys.modules if key == _PKG or key.startswith(f"{_PKG}.")]:
        sys.modules.pop(key, None)


def test_the_project_closed_nothing_of_the_session_is_left(session):
    session.note()
    assert session.end() == {OTHER_SESSION}
    (_uri, _authcfg, timeout, connection), = session.opened
    assert timeout == 3 and connection.closed
    assert all("CASCADE" not in statement for statement in session.catalog.statements())
    assert any("lock_timeout" in sql for sql, _params in session.catalog.executed)  # a DROP never holds QGIS back
    session.breaker.record_failure.assert_not_called()


def test_a_session_that_made_nothing_opens_no_connection(session):
    assert len(session.end()) == 4 and session.opened == []


def test_a_server_out_of_reach_does_not_stop_the_others(session):
    session.note("unreachable")
    session.note()
    assert session.end() == {OTHER_SESSION} and len(session.opened) == 2


def test_a_database_that_fails_does_not_stop_the_others(session):
    """An exception, not only no connection: each database is tried on its own."""
    session.note("broken")
    session.note()
    assert session.end() == {OTHER_SESSION} and len(session.opened) == 2
    session.breaker.record_failure.assert_called_once()


def test_quitting_asks_each_server_once(session):
    """QGIS is quitting, its window frozen: one attempt, and a server that did not answer is not asked again for
    another of its databases or users (a VPN closed: 3 s, not 6 s for each)."""
    session.notes.pg_note_session_objects("gis as ana", (_Uri("unreachable as ana", "db.office"), None), ())
    session.notes.pg_note_session_objects("gis as bob", (_Uri("unreachable as bob", "db.office"), None), ())
    session.note()
    assert session.end() == {OTHER_SESSION}
    assert [str(uri) for uri, *_rest in session.opened] == ["unreachable as ana", "uri"]
    assert set(session.attempts) == {1}


def test_quitting_stops_opening_connections_once_its_time_is_over(session, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(session.module, "time", types.SimpleNamespace(monotonic=lambda: now[0]))

    def slow(source_uri, authcfg_id=None, layer_name='', connect_timeout=None, max_attempts=None):
        session.opened.append(source_uri)
        now[0] += connect_timeout  # each attempt takes all the time it is given
        return None

    # the service imports the function at each call
    sys.modules[f"{_PKG}.infrastructure.utils"].get_connexion_from_uri = slow
    for index in range(5):
        session.notes.pg_note_session_objects(f"db{index}", (f"unreachable {index}", None), ())
    assert len(session.end()) == 4
    assert len(session.opened) == 2  # 3 s each: a third would start after the 5 s given


def test_the_setting_that_turns_the_cleanup_off_is_followed(session):
    session.note()
    assert len(session.end(auto_cleanup_enabled=False)) == 4 and session.opened == []


@pytest.mark.parametrize("read, layer", [
    (SOURCE_SELECTION, _Layer(_reads(SOURCE_SELECTION))),
    (BUFFERS, _Layer(_reads(BUFFERS))),
    (OF_THE_SESSION, _Layer(source=f"dbname='gis' table=\"filter_mate_temp\".\"{OF_THE_SESSION}\"")),  # added as a layer
])
def test_what_a_layer_of_the_open_project_reads_is_kept(session, read, layer):
    """The extension turned off or updated, the project stays open."""
    session.note()
    session.project.now = _Project(_Layer(gone=True), layer)
    assert session.end() == {OTHER_SESSION, read}


def test_what_a_project_saved_during_the_session_read_is_kept(session):
    session.note()
    session.service.note_project_saved(_Project(_Layer(_reads(SOURCE_SELECTION)), _Layer()))
    session.service.note_project_saved(_Project(_Layer()))  # saved again without its filter: a copy may be elsewhere
    assert session.end() == {OTHER_SESSION, SOURCE_SELECTION}


def test_what_a_favorite_carried_by_a_saved_project_reads_is_kept(session):
    session.note()
    favorites = json.dumps({"favorites": [{"name": "f", "expression": _reads(OF_THE_SESSION)}]})
    session.service.note_project_saved(_Project(favorites_backup=favorites))
    assert session.end() == {OTHER_SESSION, OF_THE_SESSION}


def test_what_a_favorite_reads_is_kept(session, tmp_path):
    session.note()
    path = tmp_path / "filterMate_db.sqlite"
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE fm_favorites (id TEXT, expression TEXT, remote_layers TEXT)")
    conn.execute("INSERT INTO fm_favorites VALUES ('1', ?, ?)", (
        _reads(OF_THE_SESSION), json.dumps({"pts": {"expression": _reads(SOURCE_SELECTION, BUFFERS)}})))
    conn.commit()
    conn.close()
    assert session.end(str(path)) == {OTHER_SESSION, OF_THE_SESSION, SOURCE_SELECTION, BUFFERS}


def test_what_the_agent_wrote_in_a_saved_project_is_kept(session):
    session.note()
    session.service.note_project_saved(_Project(agent={"panels": json.dumps({"filter": _reads(SOURCE_SELECTION)})}))
    assert session.end() == {OTHER_SESSION, SOURCE_SELECTION}


def test_nothing_goes_when_the_database_of_the_favorites_is_not_there(session, tmp_path):
    """The profile on a drive that is gone when QGIS quits, the PostgreSQL server still there."""
    session.note()
    assert len(session.end(str(tmp_path / "gone" / "filterMate_db.sqlite"))) == 4 and session.opened == []


def test_nothing_goes_when_the_favorites_cannot_be_read(session, tmp_path):
    session.note()
    path = tmp_path / "filterMate_db.sqlite"
    path.write_bytes(b"not a database, " * 100)
    assert len(session.end(str(path))) == 4 and session.opened == []


# --- 2026-12-28: dropping objects in the database of the user is off unless the profile turns it on ------------------

SETTING = "POSTGRESQL_DROP_SESSION_VIEWS_ON_CLOSE"


def _app_cleanup(session, monkeypatch, config, dockwidget=None):
    """``FilterMateApp.cleanup`` as written, with the real lifecycle service."""
    tree = ast.parse((_ROOT / "filter_mate_app.py").read_text(encoding="utf-8"))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "FilterMateApp")
    method = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "cleanup")
    namespace = {"logger": MagicMock(), "ENV_VARS": {"CONFIG_DATA": config}, "HEXAGONAL_AVAILABLE": False,
                 "POSTGRESQL_AVAILABLE": True}
    exec(compile(ast.Module(body=[method], type_ignores=[]), "filter_mate_app.py", "exec"), namespace)
    dropping = MagicMock(wraps=session.service.cleanup_postgresql_session_views)
    monkeypatch.setattr(session.service, "cleanup_postgresql_session_views", dropping)
    app = MagicMock(dockwidget=dockwidget, session_id=SID, app_postgresql_temp_schema="filter_mate_temp",
                    PROJECT_LAYERS={}, project_datasources={}, db_file_path=None, _canvas_frozen_token=None,
                    _unloading=False, _saved_file=None, _layer_settings_question=None)
    app._get_layer_lifecycle_service.return_value = session.service
    namespace["cleanup"](app)
    assert app._unloading is True  # the whole of cleanup ran
    return dropping


def _profile(value):
    return {"APP": {"OPTIONS": {SETTING: {"value": value, "choices": [True, False]}}}}


def test_dropping_the_views_is_off_in_the_shipped_settings():
    for name in ("config.default.json", "config.json"):
        option = json.loads((_ROOT / "config" / name).read_text(encoding="utf-8"))["APP"]["OPTIONS"][SETTING]
        assert option["value"] is False and option["choices"] == [True, False] and option["description"]


@pytest.mark.parametrize("config", [
    _profile(False), _profile("false"), _profile(None), {"APP": {"OPTIONS": {}}}, {}, None,
    {"APP": {"OPTIONS": {SETTING: True}}},  # not a setting as the panel writes it
])
def test_the_setting_off_nothing_is_dropped_and_nothing_opened(session, monkeypatch, config):
    session.note()
    dropping = _app_cleanup(session, monkeypatch, config)
    dropping.assert_not_called()
    assert session.opened == [] and len(session.catalog.objects) == 4


def test_the_setting_on_the_end_of_the_session_drops_its_views(session, monkeypatch):
    session.note()
    _app_cleanup(session, monkeypatch, _profile(True)).assert_called_once()
    assert {name for _kind, _schema, name in session.catalog.objects} == {OTHER_SESSION}


@pytest.mark.parametrize("switch, left", [(False, 4), (True, 1)])
def test_the_switch_of_the_session_turns_the_setting_off(session, monkeypatch, switch, left):
    session.note()
    _app_cleanup(session, monkeypatch, _profile(True), MagicMock(_pg_auto_cleanup_enabled=switch))
    assert len(session.catalog.objects) == left


def test_the_switch_of_the_session_never_turns_the_setting_on(session, monkeypatch):
    session.note()
    _app_cleanup(session, monkeypatch, _profile(False), MagicMock(_pg_auto_cleanup_enabled=True))
    assert session.opened == [] and len(session.catalog.objects) == 4
