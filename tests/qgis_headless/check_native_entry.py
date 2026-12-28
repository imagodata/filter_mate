# -*- coding: utf-8 -*-
"""The native engine launched without the dock, in a real QGIS with its GUI (Xvfb): same result as FILTERING, and
FILTERING left alone (design of the composite panels, section 9: PR 2).

    docker run --init --rm -m 3g -v "$PWD:/src:ro" qgis/qgis:ltr bash -c \\
        'dbus-run-session -- xvfb-run -a -s "-screen 0 1600x1000x24" qgis --nologo --noversioncheck --lang en \\
         --profiles-path /tmp/profiles --code /src/tests/qgis_headless/check_native_entry.py'

With ``FM_PG`` (as ``check_bbox_predicate.py``) the same steps run on PostGIS.

Per store (GeoPackage, SpatiaLite, PostGIS when given), the layers of ``check_bbox_predicate.py``:

1. FILTERING through the dock: the west square chosen, the targets ticked, Intersect, a buffer of 200 m, Filter;
   the names kept on the source and the targets, and the buffer FILTERING keeps for the source; then Unfilter.
2. What FILTERING shows and keeps (its widgets, PROJECT_LAYERS) is noted.
3. The same choice (its key, multiple selection) and settings through ``read_choice``, ``native_filter_parameters``
   and ``FilterMateApp.run_native_filter``: the same names kept; FILTERING unchanged.
4. Other settings (Disjoint, no buffer) through the entry: what Disjoint keeps; FILTERING still unchanged.
5. A custom expression that keeps nothing: refused by ``read_choice``, nothing launched.
6. FILTERING again, the west square chosen by a function that tests alone (``regexp_match``, no comparison): the same
   names kept (2026-12-27: read as a display, it chose nothing). Then the target is unticked and the unfilter task
   launched, as a script does: the source is cleared, the target keeps its filter.

Prints one PASS / FAIL / SKIP line per check; QGIS exits with 1 when one failed.
"""
import faulthandler
import importlib
import logging
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsDataSourceUri, QgsFeature, QgsGeometry, QgsProject, QgsRectangle, QgsVectorFileWriter,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QSettings, Qt, QTimer
from qgis.utils import iface
import qgis.utils

faulthandler.enable(all_threads=True)
logging.raiseExceptions = False
REPO = os.environ.get('FM_REPO') or (os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
                                     if '__file__' in globals() else '/src')
PACKAGE = 'filter_mate'
EXCLUDED = ('.git', '.github', '.claude', '.serena', '_bmad', '_bmad-output', 'dist', 'build', 'scripts',
            'knowledge', 'website', 'tests', 'docs', 'logs', '__pycache__', '*.pyc', 'test_*.py')
PG = os.environ.get('FM_PG', '')
STEP_TIMEOUT = float(os.environ.get('FM_STEP_TIMEOUT', '90'))
STATE = {'results': [], 'errors': [], 'started': time.time(), 'stores': {}}
project = QgsProject.instance()

X0, Y0, UNIT = 700000.0, 6600000.0, 100.0
BUFFER = 2 * UNIT
SOURCES = {'west': [(0, 0), (1, 0), (1, 1), (0, 1)], 'east': [(10, 0), (11, 0), (11, 1), (10, 1)]}
TARGETS = {
    'triangle': [(0.8, 2), (2, 2), (2, 0.8)],
    'touching_square': [(1, 0), (2, 0), (2, 1), (1, 1)],
    'between': [(5, 0), (6, 0), (6, 1), (5, 1)],
    'near_square': [(2.6, -1.9), (2.9, -1.9), (2.9, -1.6), (2.6, -1.6)],
}


def _show_exception(type_, value, tb, msg=None, messagebar=False, level=None):
    """qgis.utils.showException opens a modal dialog that would block the run: record and print instead."""
    text = ''.join(traceback.format_exception(type_, value, tb)).strip()
    STATE['errors'].append(f"{msg or ''} {text.splitlines()[-1] if text else value}".strip())
    print(f"   [Python exception] {msg or ''}\n{text}", flush=True)


qgis.utils.showException = _show_exception
QTimer.singleShot(12 * 60 * 1000, lambda: (print('FAIL   watchdog: not finished in 12 minutes', flush=True),
                                           os._exit(2)))


def _on_log(message, tag, level):
    if tag == 'Python error' or (tag == 'FilterMate' and level == Qgis.MessageLevel.Critical):
        STATE['errors'].append(f"[{tag}] {message[:300]}")


QgsApplication.messageLog().messageReceived.connect(_on_log)


def check(name, condition, detail=''):
    STATE['results'].append(bool(condition))
    print(f"{'PASS' if condition else 'FAIL'}   {name}" + (f"  -- {str(detail)[:500]}" if not condition else ''),
          flush=True)
    return bool(condition)


def app():
    return qgis.utils.plugins[PACKAGE].app


def dock():
    return app().dockwidget


def layer(name):
    found = project.mapLayersByName(name)
    return found[0] if found else None


def names(vector):
    return {feature['name'] for feature in vector.getFeatures()}


def tasks_idle():
    try:
        own = set(app().tasks_descriptions.values())
    except Exception:
        own = set()
    return not [task for task in QgsApplication.taskManager().activeTasks()
                if task.description().startswith('FilterMate') or task.description() in own]


def settled(seconds=2.5, condition=lambda: True):
    """Condition: no task of FilterMate for ``seconds``, and ``condition``."""
    state = {'since': None}

    def done():
        if not tasks_idle():
            state['since'] = None
            return False
        state['since'] = state['since'] or time.time()
        return time.time() - state['since'] > seconds and condition()
    return done


# --- the layers ------------------------------------------------------------------------------------------------

def polygon(points):
    ring = ', '.join(f"{X0 + x * UNIT:.1f} {Y0 + y * UNIT:.1f}" for x, y in points + points[:1])
    return f"POLYGON(({ring}))"


def memory(shapes):
    made = QgsVectorLayer('Polygon?crs=EPSG:2154&field=name:string', 'm', 'memory')
    features = []
    for name, points in shapes.items():
        feature = QgsFeature(made.fields())
        feature.setGeometry(QgsGeometry.fromWkt(polygon(points)))
        feature.setAttributes([name])
        features.append(feature)
    made.dataProvider().addFeatures(features)
    made.updateExtents()
    return made


def geopackage_store(work):
    layers = []
    for name, shapes in (('src_gpkg', SOURCES), ('tgt_gpkg', TARGETS)):
        path = os.path.join(work, name + '.gpkg')
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName = 'GPKG'
        options.layerName = name
        QgsVectorFileWriter.writeAsVectorFormatV3(memory(shapes), path, project.transformContext(), options)
        layers.append(QgsVectorLayer(f"{path}|layername={name}", name, 'ogr'))
    return layers


def spatialite_store(work):
    """A native SpatiaLite database (provider ``spatialite``); None when mod_spatialite cannot be loaded."""
    path = os.path.join(work, 'entry.sqlite')
    conn = sqlite3.connect(path)
    conn.enable_load_extension(True)
    try:
        conn.load_extension('mod_spatialite')
    except sqlite3.Error:
        try:
            conn.load_extension('mod_spatialite.so')
        except sqlite3.Error:
            conn.close()
            return None
    conn.execute('SELECT InitSpatialMetadata(1)')
    for table, shapes in (('src_sqlite', SOURCES), ('tgt_sqlite', TARGETS)):
        conn.execute(f'CREATE TABLE {table} (pk INTEGER PRIMARY KEY, name TEXT)')
        conn.execute(f"SELECT AddGeometryColumn('{table}', 'geom', 2154, 'POLYGON', 'XY')")
        conn.executemany(f'INSERT INTO {table} (name, geom) VALUES (?, GeomFromText(?, 2154))',
                         [(name, polygon(points)) for name, points in shapes.items()])
        conn.execute(f"SELECT CreateSpatialIndex('{table}', 'geom')")
    conn.commit()
    conn.close()
    return [QgsVectorLayer(f"dbname='{path}' table=\"{table}\" (geom)", table, 'spatialite')
            for table in ('src_sqlite', 'tgt_sqlite')]


def sql(query):
    import psycopg2
    conn = psycopg2.connect(PG)
    try:
        with conn.cursor() as cur:
            cur.execute(query)
        conn.commit()
    finally:
        conn.close()


def postgis_store():
    sql('CREATE EXTENSION IF NOT EXISTS postgis')
    sql('DROP SCHEMA IF EXISTS filter_mate_temp CASCADE')
    sql('DROP TABLE IF EXISTS public.src_pg, public.tgt_pg CASCADE')
    layers = []
    for table, shapes in (('src_pg', SOURCES), ('tgt_pg', TARGETS)):
        sql(f'CREATE TABLE public.{table} (id serial PRIMARY KEY, name text, geom geometry(Polygon, 2154))')
        rows = ', '.join(f"('{name}', ST_GeomFromText('{polygon(points)}', 2154))" for name, points in shapes.items())
        sql(f'INSERT INTO public.{table} (name, geom) VALUES {rows}')
        sql(f'CREATE INDEX ON public.{table} USING GIST (geom); ANALYZE public.{table}')
        uri = QgsDataSourceUri(PG)
        uri.setDataSource('public', table, 'geom', '', 'id')
        layers.append(QgsVectorLayer(uri.uri(False), table, 'postgres'))
    return layers


import copy
import json

WEST_ONLY = "\"name\" IN ('west')"
INTERSECT_WANTED = {'triangle', 'touching_square'}
DISJOINT_WANTED = {'triangle', 'between', 'near_square'}


# --- steps: each returns None, or a condition polled until true (or STEP_TIMEOUT) --------------------------------

def s_setup():
    window = iface.mainWindow()
    window.resize(1600, 1000)
    window.show()
    work = tempfile.mkdtemp(prefix='fm_entry_')
    stores = {'GeoPackage': geopackage_store(work)}
    native = spatialite_store(work)
    if native is None:
        print('SKIP   SpatiaLite: mod_spatialite cannot be loaded', flush=True)
    else:
        stores['SpatiaLite'] = native
    if PG:
        stores['PostGIS'] = postgis_store()
    else:
        print('SKIP   PostGIS: FM_PG is not set', flush=True)
    for label, (source, target) in stores.items():
        project.addMapLayers([source, target])
        check(f'{label}: the source and the targets load', source.isValid() and target.isValid()
              and names(source) == set(SOURCES) and names(target) == set(TARGETS),
              (source.isValid(), target.isValid(), source.source()[:120]))
        STATE['stores'][label] = (source.name(), target.name())
    iface.mapCanvas().setExtent(QgsRectangle(X0 - 500, Y0 - 500, X0 + 1600, Y0 + 700))


def s_open_plugin():
    settings = QSettings()
    settings.setValue('FilterMate/discord_welcome_dismissed', True)  # modal dialogs would block the run
    settings.setValue('FilterMate/whats_new_seen', 99)
    settings.setValue('qgis/digitizing/validate_geometries', 0)
    plugins = os.path.join(tempfile.mkdtemp(prefix='fm_gui_'), 'plugins')
    shutil.copytree(REPO, os.path.join(plugins, PACKAGE), ignore=shutil.ignore_patterns(*EXCLUDED))
    sys.path.insert(0, plugins)
    qgis.utils.plugin_paths.insert(0, plugins)
    qgis.utils.updateAvailablePlugins()
    started = qgis.utils.loadPlugin(PACKAGE) and qgis.utils.startPlugin(PACKAGE)
    check('plugin starts with iface', started and PACKAGE in qgis.utils.plugins)
    qgis.utils.plugins[PACKAGE].run()
    wanted = [name for pair in STATE['stores'].values() for name in pair]
    return lambda: (dock() is not None and all(layer(name).id() in app().PROJECT_LAYERS for name in wanted)
                    and tasks_idle())


def s_plan():
    steps = []
    for label, (source, target) in STATE['stores'].items():
        steps += store_steps(label, source, target)
    at = STEPS.index(s_plan) + 1
    STEPS[at:at] = steps


def set_targets(target_names):
    model = dock().checkableComboBoxLayer_filtering_layers_to_filter.model()
    for row in range(model.rowCount()):
        item = model.item(row)
        wanted = any(item.text().startswith(name + ' [') for name in target_names)
        item.setCheckState(Qt.CheckState.Checked if wanted else Qt.CheckState.Unchecked)
    button = dock().pushButton_checkable_filtering_layers_to_filter
    if not button.isChecked():
        button.setChecked(True)


def filtering_seen():
    """What FILTERING keeps (PROJECT_LAYERS, every layer) and shows (its widgets), comparable as text."""
    d = dock()
    kept = {layer_id: {section: entry.get(section) for section in ('filtering', 'exploring', 'infos')}
            for layer_id, entry in app().PROJECT_LAYERS.items()}
    shown = {'current layer': d.current_layer.id() if d.current_layer else None,
             'predicates': d.comboBox_filtering_geometric_predicates.checkedItems(),
             'predicates on': d.pushButton_checkable_filtering_geometric_predicates.isChecked(),
             'buffer': d.mQgsDoubleSpinBox_filtering_buffer_value.value(),
             'buffer on': d.pushButton_checkable_filtering_buffer_value.isChecked(),
             'targets': sorted(d.get_layers_to_filter() or []),
             'custom expression': d.mFieldExpressionWidget_exploring_custom_selection.expression(),
             'groupbox': d.current_exploring_groupbox}
    return json.dumps({'kept': kept, 'shown': shown}, sort_keys=True, default=str)


def entry_modules():
    choice = importlib.import_module(f'{PACKAGE}.adapters.native_filter.choice')
    parameters = importlib.import_module(f'{PACKAGE}.adapters.native_filter.parameters')
    return choice, parameters


def west_key(vector, infos):
    """The key of the west square, as a panel keeps it: its key field, or its feature id."""
    feature = next(vector.getFeatures(WEST_ONLY))
    pk_name = infos.get('primary_key_name')
    return feature[pk_name] if pk_name and vector.fields().indexOf(pk_name) >= 0 else feature.id()


def launch_entry(source, target, settings, outcomes):
    """The west square, by its key, and ``settings`` through the entry; True when launched."""
    choice, parameters = entry_modules()
    vector = layer(source)
    infos = app().PROJECT_LAYERS[vector.id()]['infos']
    reading = choice.read_choice(vector, infos, choice.MULTIPLE, keys=[west_key(vector, infos)])
    settings = dict(settings, has_layers_to_filter=True, layers_to_filter=[layer(target).id()])
    built = parameters.native_filter_parameters(
        vector, reading, settings, project_layers=app().PROJECT_LAYERS, project=project,
        config_data=app().CONFIG_DATA, options=dock().project_props.get('OPTIONS', {}),
        session_id=app().session_id, db_file_path=app().db_file_path, project_uuid=app().project_uuid)
    return app().run_native_filter(built, on_finished=outcomes.append)


def store_steps(label, source, target):
    seen = {}
    outcomes = []

    def pick():
        layer(target).setSubsetString('')
        combo = dock().comboBox_filtering_current_layer
        combo.setLayer(layer(source))
        asked = {'at': time.time()}

        def picked():
            # Just after the dock opens it may put back the layer it opened on (seen on 2026-12-07: the first pick
            # of the run undone, FILTERING then filtered from the other store): pick again, as a user would.
            current = dock().current_layer
            if current is not None and current.name() == source:
                return True
            if time.time() - asked['at'] > 3.0:
                combo.setLayer(layer(target))
                combo.setLayer(layer(source))
                asked['at'] = time.time()
            return False
        return settled(3.0, picked)

    def select(expression=WEST_ONLY):
        d = dock()
        d.mGroupBox_exploring_custom_selection.setChecked(True)
        d.mFieldExpressionWidget_exploring_custom_selection.setExpression(expression)
        set_targets([target])
        if not d.pushButton_checkable_filtering_geometric_predicates.isChecked():
            d.pushButton_checkable_filtering_geometric_predicates.setChecked(True)
        d.comboBox_filtering_geometric_predicates.deselectAllOptions()  # setCheckedItems only ticks
        d.comboBox_filtering_geometric_predicates.setCheckedItems(['Intersect'])
        d.pushButton_checkable_filtering_buffer_value.setChecked(True)
        d.mQgsDoubleSpinBox_filtering_buffer_value.setValue(BUFFER)

        def ready():
            filtering = app().PROJECT_LAYERS[layer(source).id()]['filtering']
            STATE['waiting'] = {'source features': len(d.get_current_features()[0] or []),
                                'targets': sorted(d.get_layers_to_filter() or []),
                                'predicates': filtering.get('geometric_predicates')}
            return (STATE['waiting']['source features'] == 1
                    and STATE['waiting']['targets'] == [layer(target).id()]
                    and STATE['waiting']['predicates'] == ['Intersect'])
        return settled(2.0, ready)

    def dock_filter():
        iface.messageBar().clearWidgets()
        dock().launchTaskEvent(False, 'filter')
        return settled()

    def dock_verify():
        seen['source'], seen['target'] = names(layer(source)), names(layer(target))
        check(f'{label}, FILTERING: Intersect with a buffer keeps what it always kept',
              seen['source'] == {'west'} and seen['target'] == INTERSECT_WANTED,
              (sorted(seen['source']), sorted(seen['target']), layer(source).subsetString()[:200],
               layer(target).subsetString()[:200]))
        kept = app().PROJECT_LAYERS[layer(source).id()]['filtering']
        check(f'{label}, FILTERING keeps the buffer it filtered with', kept.get('buffer_value') == BUFFER
              and kept.get('has_buffer_value') is True, (kept.get('buffer_value'), kept.get('has_buffer_value')))
        seen['settings'] = copy.deepcopy(kept)

    def dock_unfilter():
        dock().launchTaskEvent(False, 'unfilter')
        return settled(3.5, lambda: layer(target).subsetString() == '' and layer(source).subsetString() == '')

    def note():
        seen['filtering'] = filtering_seen()

    def entry_same():
        launched = launch_entry(source, target, seen['settings'], outcomes)
        check(f'{label}, entry: launched', launched is True)
        return settled(2.0, lambda: len(outcomes) == 1)

    def entry_same_verify():
        outcome = outcomes[-1] if outcomes else {}
        check(f'{label}, entry: completed', outcome.get('status') == 'completed', outcome.get('status'))
        kept_source, kept_target = names(layer(source)), names(layer(target))
        check(f'{label}, entry: the same features as FILTERING, on the source and the targets',
              kept_source == seen['source'] and kept_target == seen['target'],
              (sorted(kept_source), sorted(kept_target), layer(target).subsetString()[:200]))
        check(f'{label}, entry: FILTERING left as it was (its widgets, PROJECT_LAYERS)',
              filtering_seen() == seen['filtering'], 'changed')

    def reset():
        layer(source).setSubsetString('')
        layer(target).setSubsetString('')
        return settled(1.0)

    def entry_other():
        settings = dict(seen['settings'], geometric_predicates=['Disjoint'], has_geometric_predicates=True,
                        has_buffer_value=False, buffer_value=0.0)
        check(f'{label}, entry with other settings: launched', launch_entry(source, target, settings, outcomes))
        return settled(2.0, lambda: len(outcomes) == 2)

    def entry_other_verify():
        outcome = outcomes[-1] if len(outcomes) == 2 else {}
        kept = names(layer(target))
        check(f'{label}, entry: its own settings (Disjoint), not those of FILTERING',
              outcome.get('status') == 'completed' and kept == DISJOINT_WANTED,
              (outcome.get('status'), sorted(kept), layer(target).subsetString()[:200]))
        check(f'{label}, entry with other settings: FILTERING left as it was', filtering_seen() == seen['filtering'],
              'changed')

    def refused():
        choice, parameters = entry_modules()
        vector = layer(source)
        reading = choice.read_choice(vector, app().PROJECT_LAYERS[vector.id()]['infos'], choice.CUSTOM,
                                     "\"name\" = 'nowhere'")
        check(f'{label}, entry: a choice that keeps nothing is refused', reading.refusal == choice.REFUSED_KEEPS_NOTHING,
              reading)
        try:
            parameters.native_filter_parameters(vector, reading, seen['settings'], project_layers=app().PROJECT_LAYERS,
                                                project=project, config_data=app().CONFIG_DATA, options={})
            check(f'{label}, entry: nothing built from a refused choice', False, 'built')
        except ValueError:
            check(f'{label}, entry: nothing built from a refused choice', True)

    def select_by_test():
        return select('regexp_match("name", \'^wes\')')

    def dock_test_verify():
        kept_source, kept_target = names(layer(source)), names(layer(target))
        check(f'{label}, FILTERING: a function that tests alone filters as the comparison does',
              kept_source == seen['source'] and kept_target == seen['target'],
              (sorted(kept_source), sorted(kept_target), layer(source).subsetString()[:200]))

    def untick():
        set_targets([])
        return settled(2.0, lambda: not dock().get_layers_to_filter())

    def unfilter_alone():
        dock().launchTaskEvent(False, 'unfilter')
        return settled(3.5, lambda: layer(source).subsetString() == '')

    def unfilter_alone_verify():
        check(f'{label}, unfilter task without a target: the source cleared, the other layer keeps its filter',
              layer(source).subsetString() == '' and layer(target).subsetString() != ''
              and names(layer(target)) == seen['target'],
              (layer(source).subsetString()[:200], layer(target).subsetString()[:200]))

    steps = [pick, select, dock_filter, dock_verify, dock_unfilter, note, entry_same, entry_same_verify, reset,
             entry_other, entry_other_verify, reset, refused, pick, select_by_test, dock_filter, dock_test_verify,
             untick, unfilter_alone, unfilter_alone_verify, reset]
    named = []
    for number, step in enumerate(steps):
        def run(step=step):
            return step()
        run.__name__ = f'{step.__name__}_{source}_{number}'
        named.append(run)
    return named


def s_finish():
    check('no Python error and no critical message of FilterMate', not STATE['errors'],
          '; '.join(STATE['errors'][:3]))
    failed = STATE['results'].count(False)
    print(f"\nchecks {len(STATE['results'])} failed {failed} in {time.time() - STATE['started']:.1f}s "
          f"(QGIS {Qgis.QGIS_VERSION}, stores {', '.join(STATE['stores'])})", flush=True)
    os._exit(1 if failed else 0)  # the exit code of QGIS is the result


STEPS = [s_setup, s_open_plugin, s_plan, s_finish]


def run_step(index=0):
    step = STEPS[index]
    STATE['waiting'] = None
    print(f"-- {step.__name__} ({time.time() - STATE['started']:.1f}s)", flush=True)
    try:
        until = step()
    except Exception:
        check(f"{step.__name__} raised", False, traceback.format_exc().strip().splitlines()[-1])
        print(traceback.format_exc(), flush=True)
        until = None
        if step in (s_setup, s_open_plugin, s_plan):
            QTimer.singleShot(0, lambda: run_step(STEPS.index(s_finish)))
            return
    wait(index, until, time.time())


def wait(index, until, since):
    """Poll ``until`` every 250 ms, then move on (a timeout is reported, the next check tells what failed)."""
    if until is not None:
        try:
            done = until()
        except Exception:
            done = False
        if not done and time.time() - since < STEP_TIMEOUT:
            QTimer.singleShot(250, lambda: wait(index, until, since))
            return
        if not done:
            print(f"   (timeout after {STEP_TIMEOUT:.0f}s waiting at the end of {STEPS[index].__name__}: "
                  f"{STATE.get('waiting')})", flush=True)
    QTimer.singleShot(300, lambda: run_step(index + 1))


QTimer.singleShot(2000, run_step)
