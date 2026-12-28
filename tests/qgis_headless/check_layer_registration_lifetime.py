"""Real QgsTask.run()/finished() and deleted C++ layers, without installing the plugin.

Run with the Python of an official QGIS image:
    QT_QPA_PLATFORM=offscreen python3 tests/qgis_headless/check_layer_registration_lifetime.py

Only persistence/property fixtures and the message bar host are replaced. The full registration loop,
exception handling, snapshots, cancellation and completion are production code.
A barrier imposes the removal at the last registration boundary; no sleeps are
used to guess when the worker is there. Settings and SQLite stay disposable.

The unreadable files (2026-12-27) are registered with production code only, the FilterMate database included: a
GeoPackage another connection holds and one without its gpkg_geometry_columns, in the middle of a batch.
"""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import time
import traceback
import types

ROOT = Path(os.environ.get('FM_REPO') or Path(__file__).resolve().parents[2])
WORK = Path(tempfile.mkdtemp(prefix='fm-registration-lifetime-'))
for key, folder in (('QGIS_CUSTOM_CONFIG_PATH', 'profile'), ('QGIS_AUTH_DB_DIR_PATH', 'auth'),
                    ('FILTERMATE_LOG_DIR', 'logs'), ('TMPDIR', 'tmp')):
    target = WORK / folder
    target.mkdir()
    os.environ[key] = str(target)
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.dont_write_bytecode = True
package = types.ModuleType('filter_mate')
package.__path__ = [str(ROOT)]
sys.modules['filter_mate'] = package

from osgeo import gdal, ogr, osr  # noqa: E402
from qgis.core import Qgis, QgsApplication, QgsProject, QgsVectorLayer  # noqa: E402
from qgis.PyQt import sip  # noqa: E402
from qgis.PyQt.QtCore import QSettings, QT_VERSION_STR, PYQT_VERSION_STR  # noqa: E402

QSettings.setDefaultFormat(QSettings.Format.IniFormat)
for scope in (QSettings.Scope.UserScope, QSettings.Scope.SystemScope):
    QSettings.setPath(QSettings.Format.IniFormat, scope, str(WORK / 'profile'))
app = QgsApplication([], False, str(WORK / 'profile'))
app.initQgis()
project = QgsProject.instance()
from filter_mate.config.config import ENV_VARS  # noqa: E402
ENV_VARS.update(PROJECT=project, PATH_ABSOLUTE_PROJECT=str(WORK))
from filter_mate.core.tasks import layer_management_task as task_module  # noqa: E402
from filter_mate.filtermate_core.domain.layer_facts import id_of  # noqa: E402

LayersManagementEngineTask = task_module.LayersManagementEngineTask
messages = []
# Standalone QgsApplication has no iface; record the messages finished() would
# send to QGIS, including the unwanted critical report on the unfixed baseline.
task_module.iface = types.SimpleNamespace(messageBar=lambda: types.SimpleNamespace(
    pushMessage=lambda *args, **kwargs: messages.append((args, kwargs))))
results = []


def check(label, condition, detail=None):
    results.append(bool(condition))
    print(('PASS ' if condition else 'FAIL ') + label +
          ((' ' + json.dumps(detail, default=str)) if detail is not None else ''), flush=True)


class Registration(LayersManagementEngineTask):
    """Use small known properties to stop at the same final id_of as the report."""

    def __init__(self, layers):
        self.entered, self.resume = threading.Event(), threading.Event()
        self.first = layers[0]
        config = {'CURRENT_PROJECT': {'OPTIONS': {'LAYERS': {'LAYER_PROPERTIES_COUNT': 1}}}}
        super().__init__('Registration lifetime recipe', 'add_layers', {'task': {
            'layers': layers, 'config_data': config, 'db_file_path': str(WORK / 'fixture.sqlite'),
            'project_uuid': 'disposable-project', 'project_layers': {},
            'reset_all_layers_variables_flag': False,
        }})

    def _safe_spatialite_connect(self):
        return sqlite3.connect(str(WORK / 'fixture.sqlite'))

    def _load_existing_layer_properties(self, layer):
        return {'infos': {'layer_name': id_of(layer), 'layer_geometry_type': 'GeometryType.Point'},
                'exploring': {}, 'filtering': {}}

    def _apply_project_settings(self, *_args, **_kwargs):
        pass

    def _migrate_legacy_geometry_field(self, *_args):
        pass

    def _migrate_unreliable_primary_key(self, *_args):
        pass

    def insert_properties_to_spatialite(self, *_args):
        pass

    def _drop_missing_layers(self, layer_props):
        if layer_props['infos']['layer_id'] == self.first_id:
            self.entered.set()
            if not self.resume.wait(10):
                raise TimeoutError('main thread did not resume registration')


def exercise(change):
    messages.clear()
    layers = [QgsVectorLayer('Point?crs=EPSG:4326', name, 'memory') for name in ('first', 'survivor')]
    for layer in layers:
        project.addMapLayer(layer)
    identifiers = [layer.id() for layer in layers]
    task = Registration(layers)
    task.first_id = identifiers[0]
    outcome = {}

    def run():
        outcome['returned'] = task.run()
    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    reached = task.entered.wait(10)
    check(change + ': worker reached the last registration boundary', reached)
    if reached:
        if change == 'remove one':
            project.removeMapLayer(identifiers[0])
        elif change == 'clear and cancel':
            project.clear()
            task.cancel()
    task.resume.set()
    worker.join(10)
    check(change + ': worker ends without an exception', not worker.is_alive() and task.exception is None,
          {'returned': outcome.get('returned'), 'exception': repr(task.exception)})
    if worker.is_alive():
        raise RuntimeError('registration worker did not end')
    expected = identifiers if change == 'control' else identifiers[1:] if change == 'remove one' else []
    check(change + ': only surviving layers are reported', sorted(task.changed_layer_ids) == sorted(expected),
          task.changed_layer_ids)
    if change != 'control':
        check(change + ': the fixture really destroyed the C++ layer', sip.isdeleted(layers[0]))
    if change == 'clear and cancel':
        delivered = []
        task.resultingLayers.connect(delivered.append)
        task._deferred_layer_variables[:] = [(identifiers[0], 'filterMate_value', True)]
        task.settings_to_ask[identifiers[0]] = {'exploring': {}}
        task.finished(False)
        app.processEvents()
        check('clear and cancel: no old result, deferred write or question', not delivered
              and not task._deferred_layer_variables and not task.settings_to_ask and not messages)
    else:
        task._layer_facts.release()
    project.clear()


class NewLayers(LayersManagementEngineTask):
    """Every line of the registration, on a provider that does not name the geometry column (QGIS before 3.42)."""

    def __init__(self, layers, database):
        config = {'CURRENT_PROJECT': {'OPTIONS': {'LAYERS': {'LAYER_PROPERTIES_COUNT': 1}}}}
        super().__init__('Unreadable files recipe', 'add_layers', {'task': {
            'layers': layers, 'config_data': config, 'db_file_path': str(database),
            'project_uuid': 'disposable-project', 'project_layers': {},
            'reset_all_layers_variables_flag': False,
        }})

    @staticmethod
    def _provider_geometry_column(_layer):
        return ''


def geopackage(name):
    path = WORK / (name + '.gpkg')
    source = ogr.GetDriverByName('GPKG').CreateDataSource(str(path))
    reference = osr.SpatialReference()
    reference.ImportFromEPSG(2154)
    table = source.CreateLayer(name, reference, ogr.wkbPoint, ['GEOMETRY_NAME=shape'])
    table.CreateField(ogr.FieldDefn('label', ogr.OFTString))
    for index in range(3):
        feature = ogr.Feature(table.GetLayerDefn())
        feature.SetField('label', str(index))
        feature.SetGeometry(ogr.CreateGeometryFromWkt('POINT(%d %d)' % (index, index)))
        table.CreateFeature(feature)
    feature = table = source = None  # written and closed
    layer = QgsVectorLayer(str(path) + '|layername=' + name, name, 'ogr')
    project.addMapLayer(layer)
    return path, layer


def exercise_unreadable_files():
    ogr.UseExceptions()
    # No WAL, which QGIS 3.28 asks for and where a writer keeps no reader out
    gdal.SetConfigOption('OGR_SQLITE_JOURNAL', 'DELETE')
    paths, layers = zip(*(geopackage(name) for name in ('before', 'held', 'bare', 'after')))
    check('unreadable: the four layers are valid', all(layer.isValid() and layer.isSpatial() for layer in layers))
    with closing(sqlite3.connect(str(paths[2]))) as bare:
        bare.execute('DROP TABLE gpkg_geometry_columns')
        bare.commit()
    database = WORK / 'registered.sqlite'
    with closing(sqlite3.connect(str(database))) as known:
        known.execute('CREATE TABLE fm_project_layers_properties (id TEXT PRIMARY KEY, _updated_at DATETIME NOT NULL,'
                      ' fk_project TEXT NOT NULL, layer_id TEXT NOT NULL, meta_type TEXT NOT NULL,'
                      ' meta_key TEXT NOT NULL, meta_value TEXT NOT NULL,'
                      ' UNIQUE(fk_project, layer_id, meta_type, meta_key) ON CONFLICT REPLACE)')
        known.commit()
    connect, opened = sqlite3.connect, []

    class Opened(sqlite3.Connection):
        closed = False

        def close(self):
            self.closed = True
            super().close()

    def spy(path, *args, **kwargs):
        if '.gpkg' not in str(path):
            return connect(path, *args, **kwargs)
        opened.append(connect(path, *args, factory=Opened, check_same_thread=False, **kwargs))
        return opened[-1]

    with closing(connect(str(paths[1]), timeout=0.2, isolation_level=None)) as other:
        other.execute('PRAGMA journal_mode=DELETE')
        other.execute('BEGIN EXCLUSIVE')
        try:
            with closing(connect(str(paths[1]), timeout=0.2)) as reader:
                reader.execute('SELECT * FROM gpkg_geometry_columns').fetchall()
            refused = ''
        except sqlite3.Error as error:
            refused = str(error)
        check('unreadable: another connection really holds the second file', 'locked' in refused, refused)
        task, outcome = NewLayers(list(layers), database), {}
        sqlite3.connect = spy
        try:
            worker = threading.Thread(target=lambda: outcome.update(returned=task.run()), daemon=True)
            worker.start()
            worker.join(120)
        finally:
            sqlite3.connect = connect
        other.execute('ROLLBACK')
    if worker.is_alive():
        raise RuntimeError('registration worker did not end')
    check('unreadable: the task ends well', outcome.get('returned') is True and task.exception is None,
          {'returned': outcome.get('returned'), 'exception': repr(task.exception)})
    check('unreadable: the four layers are registered', task.changed_layer_ids == [layer.id() for layer in layers],
          task.changed_layer_ids)
    columns = {entry['infos']['layer_name']: entry['infos']['layer_geometry_field']
               for entry in task.project_layers.values()}
    check('unreadable: a file that is read gives its column, the others none: no name nobody read is kept',
          columns == {'before': 'shape', 'held': 'NULL', 'bare': 'NULL', 'after': 'shape'}, columns)
    check('unreadable: the user is told once for each of the two files', len(task._deferred_warnings) == 2
          and all(name in text for name, text in zip(('held.gpkg', 'bare.gpkg'), task._deferred_warnings)),
          task._deferred_warnings)
    # Twice each: for its geometry column, and for whether the layer is a view of it, whose key is to be proven (2026-12-28)
    check('unreadable: each file is closed again', len(opened) == 8 and all(one.closed for one in opened),
          [one.closed for one in opened])
    with closing(sqlite3.connect(str(database))) as known:
        stored = known.execute('SELECT COUNT(DISTINCT layer_id) FROM fm_project_layers_properties').fetchone()[0]
    check('unreadable: the four layers are in the FilterMate database', stored == 4, stored)
    task._layer_facts.release()
    # The next opening, once the other program has let the second file go
    again = NewLayers(list(layers), database)
    returned = again.run()
    columns = {entry['infos']['layer_name']: entry['infos']['layer_geometry_field']
               for entry in again.project_layers.values()}
    check('unreadable: the file let go gives its column at the next opening', returned is True
          and columns == {'before': 'shape', 'held': 'shape', 'bare': 'NULL', 'after': 'shape'}, columns)
    with closing(sqlite3.connect(str(database))) as known:
        stored = known.execute("SELECT meta_value FROM fm_project_layers_properties WHERE layer_id = ? AND"
                               " meta_key = 'layer_geometry_field'", (layers[1].id(),)).fetchall()
    check('unreadable: which the FilterMate database keeps', stored == [('shape',)], stored)
    again._layer_facts.release()
    # Another window of QGIS writes in the FilterMate database: the layers are known for the session (2026-12-28)
    other_layers = [geopackage(name)[1] for name in ('first', 'second')]
    with closing(connect(str(database), timeout=0.2, isolation_level=None)) as other:
        other.execute('BEGIN IMMEDIATE')
        held = NewLayers(other_layers, database)
        held._database_held = True  # as after the first wait of 60 s
        started = time.monotonic()
        returned = held.run()
        spent = time.monotonic() - started
        other.execute('ROLLBACK')
    check('held database: the layers it cannot take are registered', returned is True and held.exception is None
          and held.changed_layer_ids == [layer.id() for layer in other_layers],
          {'returned': returned, 'exception': repr(held.exception), 'layers': held.changed_layer_ids})
    check('held database: a wait of 1 s for each write, not 60', spent < 20, spent)
    held._layer_facts.release()
    project.clear()


print(json.dumps({'qgis': Qgis.QGIS_VERSION, 'qt': QT_VERSION_STR,
                  'pyqt': PYQT_VERSION_STR, 'python': sys.version}), flush=True)
try:
    for scenario in ('control', 'remove one', 'clear and cancel'):
        exercise(scenario)
    exercise_unreadable_files()
except Exception:
    traceback.print_exc()
    results.append(False)
print(f'{sum(results)}/{len(results)} passed', flush=True)
sys.stdout.flush()
os._exit(0 if all(results) else 1)
