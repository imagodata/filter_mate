# -*- coding: utf-8 -*-
"""
A PostgreSQL layer as FilterMate registers it (QGIS GUI under Xvfb, a PostGIS server).

2026-12-21: the task that registers the layers named PostgreSQL ``"postgres"`` while the detection answers
``"postgresql"``. A PostgreSQL layer was stored without its schema and as one PostgreSQL does not filter, and the
message of a filter said « OGR (fallback) ». Checked here, in a schema that is not ``public`` and with a geometry
column that is not ``geom``:

* a layer just added: its backend, its schema, its geometry column, « filtered by PostgreSQL », and the message of a
  filter;
* a layer stored before the fix (its two values put back as they were, the project closed and opened again):
  corrected once, in the panel and in the database of FilterMate;
* nothing of it creates an index in the database of the user: the table has none on its geometry when it starts,
  and none when it ends.

A PostgreSQL / PostGIS server is needed (``FM_PG``, a libpq connection string):

    docker network create fm_pg_net
    docker run -d --name fm_pg --network fm_pg_net -e POSTGRES_PASSWORD=fm postgis/postgis:16-3.4
    docker run --init --rm --network fm_pg_net -v "$PWD:/src:ro" -e DBUS_SESSION_BUS_ADDRESS=disabled: \\
        -e FM_PG="host=fm_pg port=5432 dbname=postgres user=postgres password=fm" qgis/qgis:ltr bash -c \\
        'xvfb-run -a qgis --nologo --noversioncheck --profiles-path /tmp/p \\
         --code /src/tests/qgis_headless/check_pg_layer_registration.py'
"""
import faulthandler
import logging
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import traceback

from qgis.core import Qgis, QgsApplication, QgsDataSourceUri, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QSettings, QTimer
from qgis.utils import iface
import qgis.utils

STATE = {'results': [], 'errors': [], 'corrected': [], 'started': time.time()}
faulthandler.enable(all_threads=True)
PG = os.environ.get('FM_PG', 'host=fm_pg port=5432 dbname=postgres user=postgres password=fm')
REPO = os.environ.get('FM_REPO') or (os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
                                     if '__file__' in globals() else '/src')
PACKAGE = 'filter_mate'
EXCLUDED = ('.git', '.github', '.claude', '.serena', '_bmad', '_bmad-output', 'dist', 'build', 'scripts',
            'knowledge', 'website', 'tests', 'docs', 'logs', '__pycache__', '*.pyc', 'test_*.py')
SCHEMA, TABLE, GEOMETRY, NAME = 'fm_reseau', 'fm_cables', 'geometrie', 'cables'
KEYS = ('postgresql_connection_available', 'layer_schema')
project = QgsProject.instance()


def _show_exception(type_, value, tb, msg=None, messagebar=False, level=None):
    text = ''.join(traceback.format_exception(type_, value, tb)).strip()
    STATE['errors'].append(f"{msg or ''} {text.splitlines()[-1] if text else value}".strip())
    print(f"   [Python exception] {msg or ''}\n{text}", flush=True)


qgis.utils.showException = _show_exception
QTimer.singleShot(8 * 60 * 1000, lambda: (print('FAIL   watchdog', flush=True), os._exit(2)))


def _on_log(message, tag, level):
    if tag == 'Python error' or (tag == 'FilterMate' and level == Qgis.MessageLevel.Critical):
        STATE['errors'].append(f"[{tag}] {message[:300]}")


QgsApplication.messageLog().messageReceived.connect(_on_log)


class _Records(logging.Handler):
    def emit(self, record):
        text = record.getMessage()
        if record.levelno >= logging.ERROR:
            STATE['errors'].append(f"[{record.name}] {text[:300]}")
        elif 'corrected once' in text:
            STATE['corrected'].append(text)


_RECORDS = _Records(level=logging.INFO)


def watch_plugin_loggers():
    for name, logger in list(logging.root.manager.loggerDict.items()):
        if isinstance(logger, logging.Logger) and name.split('.')[0] in ('FilterMate', 'filter_mate') \
                and _RECORDS not in logger.handlers:
            logger.addHandler(_RECORDS)
            if logger.level > logging.INFO or logger.level == logging.NOTSET:
                logger.setLevel(logging.INFO)


def report(status, name, detail=''):
    STATE['results'].append((status, name))
    print(f"{status:<5}  {name}  {detail}".rstrip(), flush=True)


def check(name, condition, detail=''):
    report('PASS' if condition else 'FAIL', name, detail)


def sql(query, fetch=True):
    import psycopg2
    conn = psycopg2.connect(PG)
    try:
        with conn.cursor() as cur:
            cur.execute(query)
            rows = cur.fetchall() if fetch and cur.description else []
        conn.commit()
        return rows
    finally:
        conn.close()


def app():
    return qgis.utils.plugins[PACKAGE].app


def layer():
    found = project.mapLayersByName(NAME)
    return found[0] if found else None


def infos():
    return app().PROJECT_LAYERS.get(STATE['id'], {}).get('infos', {})


def tasks_idle():
    own = set(app().tasks_descriptions.values())
    return not [task for task in QgsApplication.taskManager().activeTasks()
                if task.description().startswith('FilterMate') or task.description() in own]


def registered():
    return layer() is not None and STATE['id'] in app().PROJECT_LAYERS and tasks_idle()


def indexes():
    return sorted(row[0] for row in sql(
        f"SELECT indexname FROM pg_indexes WHERE schemaname = '{SCHEMA}' AND tablename = '{TABLE}'"))


def stored():
    """{key: text} of the two values, in the database of FilterMate."""
    conn = sqlite3.connect(app().db_file_path)
    try:
        return dict(conn.execute(
            "SELECT meta_key, meta_value FROM fm_project_layers_properties WHERE layer_id = ? AND meta_type = 'infos' "
            "AND meta_key IN (?, ?)", (STATE['id'],) + KEYS).fetchall())
    finally:
        conn.close()


def message_of_a_filter(as_a_target=False):
    """What the message of a filter says of the backend, for the layer as it is registered.

    Filtered alone, or ``as_a_target`` of a layer that is not a PostgreSQL one (a memory layer, with what is
    registered for such a layer: ``postgresql_connection_available`` False).
    """
    module = sys.modules[type(app()).__module__]
    said, real = [], module.show_backend_info
    module.show_backend_info = lambda provider_type, count=1, operation='filter', is_fallback=False: said.append(
        (provider_type, is_fallback))
    try:
        if as_a_target:
            zones = QgsVectorLayer('Polygon?crs=EPSG:2154', 'zones', 'memory')
            source = {'layer_id': zones.id(), 'layer_provider_type': 'ogr', 'postgresql_connection_available': False}
            app()._show_filter_start_message('filter', {'infos': source}, [dict(infos())], [layer()], zones)
        else:
            app()._show_filter_start_message('filter', {'infos': dict(infos())}, [], [], layer())
    finally:
        module.show_backend_info = real
    return said[0] if said else None


# --- steps ---------------------------------------------------------------------------------------

def s_setup():
    iface.mainWindow().resize(1600, 1000)
    iface.mainWindow().show()
    sql("CREATE EXTENSION IF NOT EXISTS postgis", fetch=False)
    sql(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE; CREATE SCHEMA {SCHEMA}", fetch=False)
    sql(f"CREATE TABLE {SCHEMA}.{TABLE} AS SELECT n::int AS id, 'c' || n AS nom, "
        f"ST_SetSRID(ST_MakeLine(ST_MakePoint(700000 + n, 6599000), ST_MakePoint(700001 + n, 6599001)), 2154)"
        f"::geometry(LineString, 2154) AS {GEOMETRY} FROM generate_series(1, 50) n", fetch=False)
    sql(f"ALTER TABLE {SCHEMA}.{TABLE} ADD PRIMARY KEY (id)", fetch=False)
    STATE['indexes'] = indexes()
    uri = QgsDataSourceUri(PG)
    uri.setDataSource(SCHEMA, TABLE, GEOMETRY, '', 'id')
    cables = QgsVectorLayer(uri.uri(False), NAME, 'postgres')
    project.addMapLayer(cables)
    STATE['id'] = cables.id()
    STATE['path'] = os.path.join(tempfile.mkdtemp(prefix='fm_pg_reg_'), 'cables.qgz')
    check('the PostGIS layer loads, its table without an index on its geometry',
          cables.isValid() and cables.featureCount() == 50 and len(STATE['indexes']) == 1, str(STATE['indexes']))
    check('the project is saved before the plugin starts', project.write(STATE['path']))


def s_open_plugin():
    settings = QSettings()
    settings.setValue('FilterMate/discord_welcome_dismissed', True)
    settings.setValue('FilterMate/whats_new_seen', 99)
    plugins = os.path.join(tempfile.mkdtemp(prefix='fm_pg_'), 'plugins')
    shutil.copytree(REPO, os.path.join(plugins, PACKAGE), ignore=shutil.ignore_patterns(*EXCLUDED))
    sys.path.insert(0, plugins)
    qgis.utils.plugin_paths.insert(0, plugins)
    qgis.utils.updateAvailablePlugins()
    check('plugin starts', qgis.utils.loadPlugin(PACKAGE) and qgis.utils.startPlugin(PACKAGE))
    qgis.utils.plugins[PACKAGE].run()
    return lambda: app().dockwidget is not None and registered()


def said_of_the_layer(label):
    found = infos()
    check(f'{label}: its backend is PostgreSQL', found.get('layer_provider_type') == 'postgresql',
          repr(found.get('layer_provider_type')))
    check(f'{label}: PostgreSQL filters it', found.get('postgresql_connection_available') is True,
          repr(found.get('postgresql_connection_available')))
    check(f'{label}: its schema is the one of its source', found.get('layer_schema') == SCHEMA,
          repr(found.get('layer_schema')))
    check(f'{label}: its geometry column is the one of its source', found.get('layer_geometry_field') == GEOMETRY,
          repr(found.get('layer_geometry_field')))
    said = message_of_a_filter()
    check(f'{label}: the message of a filter names PostgreSQL, not « OGR (fallback) »', said == ('postgresql', False),
          repr(said))
    said = message_of_a_filter(as_a_target=True)
    check(f'{label}: the same when it is filtered from a layer that is not a PostgreSQL one',
          said == ('postgresql', False), repr(said))
    check(f'{label}: the database of FilterMate holds the same',
          stored() == {'postgresql_connection_available': 'True', 'layer_schema': SCHEMA}, repr(stored()))


def s_added_check():
    check('a layer just added: registered', registered(), str(sorted(app().PROJECT_LAYERS)))
    said_of_the_layer('a layer just added')
    check('a layer just added: nothing was corrected', not STATE['corrected'], str(STATE['corrected']))


def s_as_before_the_fix():
    """The two values as every version stored them until 2026-12-21, the project saved, then closed."""
    project.write(STATE['path'])
    conn = sqlite3.connect(app().db_file_path)
    try:
        conn.execute("UPDATE fm_project_layers_properties SET meta_value = 'False' WHERE layer_id = ? "
                     "AND meta_type = 'infos' AND meta_key = 'postgresql_connection_available'", (STATE['id'],))
        conn.execute("UPDATE fm_project_layers_properties SET meta_value = 'NULL' WHERE layer_id = ? "
                     "AND meta_type = 'infos' AND meta_key = 'layer_schema'", (STATE['id'],))
        conn.commit()
    finally:
        conn.close()
    check('a layer stored before the fix: its two values put back as they were',
          stored() == {'postgresql_connection_available': 'False', 'layer_schema': 'NULL'}, repr(stored()))
    project.clear()
    return lambda: STATE['id'] not in app().PROJECT_LAYERS and tasks_idle()


def s_open_again():
    check('a layer stored before the fix: the project opens again', project.read(STATE['path']))
    return registered


def s_stored_check():
    check('a layer stored before the fix: registered again, under the same id', registered(),
          str(sorted(app().PROJECT_LAYERS)))
    said_of_the_layer('a layer stored before the fix')
    mine = [text for text in STATE['corrected'] if text.startswith('PostgreSQL layer')]
    check('a layer stored before the fix: corrected once, and nothing else of it', len(mine) == 1
          and len(STATE['corrected']) == 1, str(STATE['corrected']))


def s_indexes_check():
    check('no index was created in the database of the user', indexes() == STATE['indexes'],
          f"{STATE['indexes']} -> {indexes()}")


def s_finish():
    check('no Python error and no FilterMate critical message', not STATE['errors'], '; '.join(STATE['errors'][:3]))
    failed = [name for status, name in STATE['results'] if status == 'FAIL']
    try:
        sql(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE", fetch=False)
    except Exception:  # noqa: BLE001 - the result is said either way
        pass
    print(f"\n{len(STATE['results']) - len(failed)} passed, {len(failed)} failed in "
          f"{time.time() - STATE['started']:.1f}s (QGIS {Qgis.QGIS_VERSION}, PostGIS)", flush=True)
    os._exit(1 if failed else 0)


STEPS = [s_setup, s_open_plugin, s_added_check, s_as_before_the_fix, s_open_again, s_stored_check, s_indexes_check,
         s_finish]


def run_step(index=0):
    if PACKAGE in qgis.utils.plugins:
        watch_plugin_loggers()
    step = STEPS[index]
    print(f"-- {step.__name__} ({time.time() - STATE['started']:.1f}s)", flush=True)
    try:
        until = step()
    except Exception:
        report('FAIL', f"{step.__name__} raised", traceback.format_exc().strip().splitlines()[-1])
        print(traceback.format_exc(), flush=True)
        until = None
        if step in (s_setup, s_open_plugin):
            QTimer.singleShot(0, lambda: run_step(STEPS.index(s_finish)))
            return
    wait(index, until, time.time())


def wait(index, until, since):
    if until is not None:
        try:
            done = until()
        except Exception:
            done = False
        if not done and time.time() - since < 90:
            QTimer.singleShot(250, lambda: wait(index, until, since))
            return
        if not done:
            print(f"   (timeout at the end of {STEPS[index].__name__})", flush=True)
    QTimer.singleShot(300, lambda: run_step(index + 1))


QTimer.singleShot(2000, run_step)
