"""Real QgsTask.run()/finished() and deleted C++ layers, without installing the plugin.

Run with the Python of an official QGIS image:
    QT_QPA_PLATFORM=offscreen python3 tests/qgis_headless/check_layer_registration_lifetime.py

Only persistence/property fixtures and the message bar host are replaced. The full registration loop,
exception handling, snapshots, cancellation and completion are production code.
A barrier imposes the removal at the last registration boundary; no sleeps are
used to guess when the worker is there. Settings and SQLite stay disposable.
"""
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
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


print(json.dumps({'qgis': Qgis.QGIS_VERSION, 'qt': QT_VERSION_STR,
                  'pyqt': PYQT_VERSION_STR, 'python': sys.version}), flush=True)
try:
    for scenario in ('control', 'remove one', 'clear and cancel'):
        exercise(scenario)
except Exception:
    traceback.print_exc()
    results.append(False)
print(f'{sum(results)}/{len(results)} passed', flush=True)
sys.stdout.flush()
os._exit(0 if all(results) else 1)
