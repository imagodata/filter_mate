# -*- coding: utf-8 -*-
"""BBOX in a real QGIS with its GUI (Xvfb): the FILTERING tab (native engine) and the cross filter, same layers.

    docker run --init --rm -m 3g -v "$PWD:/src:ro" qgis/qgis:ltr bash -c \\
        'dbus-run-session -- xvfb-run -a -s "-screen 0 1600x1000x24" qgis --nologo --noversioncheck --lang en \\
         --profiles-path /tmp/profiles --code /src/tests/qgis_headless/check_bbox_predicate.py'

With ``FM_PG`` (``host=fm_pg port=5432 dbname=postgres user=postgres password=fm``: the network and the container
of ``check_pg_buffer_expression.py``) the same cases run on PostGIS, where BBOX is the index operator ``&&``.

2026-12-07. BBOX keeps a target whose bounding box meets the bounding box of ONE source element (after its buffer),
never the box of their union. The source is two squares of 100 m, 900 m apart; around them:

    triangle         its box meets the box of the west square, its shape does not
    touching_square  shares a side of the west square
    between          between the squares: in the box of their union only
    near_square      in the corner of the box of the west square buffered by 200 m, 226 m from the square itself

Each store (GeoPackage, SpatiaLite, PostGIS when given) holds the source and the targets. The dock filters them
through the native engine (the squares chosen in EXPLORING, the predicates ticked, Filter, Unfilter); the public
API (``operations.cross_filter``) then filters the same layers through the cross engine.

The last case chooses the west square alone: the rectangle the target is read on is then the box of that square,
which the triangle does not enter. A GeoPackage or a Shapefile gives a rectangle the features whose SHAPE meets it
(GDAL), so a target read that way lost the triangle; with both squares the rectangle was wide enough to hide it.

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
BOTH, WEST = ('west', 'east'), ('west',)
# What is checked, the predicates ticked, the buffer, the targets kept, the squares chosen.
CASES = (
    ('BBOX keeps the boxes that meet', ['BBOX'], 0.0, {'triangle', 'touching_square'}, BOTH),
    ('BBOX with a buffer', ['BBOX'], BUFFER, {'triangle', 'touching_square', 'near_square'}, BOTH),
    ('BBOX or Disjoint keeps a target when either holds', ['BBOX', 'Disjoint'], 0.0, set(TARGETS), BOTH),
    ('Intersect keeps what it kept', ['Intersect'], 0.0, {'touching_square'}, BOTH),
    ('Intersect with the same buffer leaves the corner of the box out', ['Intersect'], BUFFER,
     {'triangle', 'touching_square'}, BOTH),
    ('BBOX of one element keeps a target whose shape stays out of its box', ['BBOX'], 0.0,
     {'triangle', 'touching_square'}, WEST),
)


def selection(chosen):
    return '"name" IN ({})'.format(', '.join(f"'{name}'" for name in chosen))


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
    path = os.path.join(work, 'bbox.sqlite')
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


# --- steps: each returns None, or a condition polled until true (or STEP_TIMEOUT) --------------------------------

def s_setup():
    window = iface.mainWindow()
    window.resize(1600, 1000)
    window.show()
    work = tempfile.mkdtemp(prefix='fm_bbox_')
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
    """The steps of every store, made once the layers are registered."""
    combo = dock().comboBox_filtering_geometric_predicates
    offered = [combo.itemText(index) for index in range(combo.count())]
    check('the FILTERING tab offers BBOX after the eight predicates of Processing',
          offered == ['Intersect', 'Contain', 'Disjoint', 'Equal', 'Touch', 'Overlap', 'Are within', 'Cross', 'BBOX'],
          offered)
    steps = []
    for label, (source, target) in STATE['stores'].items():
        steps += dock_steps(label, source, target) + [cross_step(label, source, target)]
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


def dock_steps(label, source, target):
    """The native engine, as a user runs it: the source, both squares, the target, the predicates, Filter."""

    def pick():
        layer(target).setSubsetString('')
        combo = dock().comboBox_filtering_current_layer
        combo.setLayer(layer(source))
        asked = {'at': time.time()}

        def picked():
            # Just after the dock opens it may put back the layer it opened on (seen on 2026-12-07: the first pick
            # of the run undone, every step after it waited for its timeout): pick again, as a user would.
            current = dock().current_layer
            if current is not None and current.name() == source:
                return True
            if time.time() - asked['at'] > 3.0:
                combo.setLayer(layer(target))
                combo.setLayer(layer(source))
                asked['at'] = time.time()
            return False
        return settled(3.0, picked)

    steps = [pick]
    for number, (title, predicates, buffer, wanted, chosen) in enumerate(CASES):
        def select(predicates=predicates, buffer=buffer, chosen=chosen):
            d = dock()
            d.mGroupBox_exploring_custom_selection.setChecked(True)
            d.mFieldExpressionWidget_exploring_custom_selection.setExpression(selection(chosen))
            set_targets([target])
            if not d.pushButton_checkable_filtering_geometric_predicates.isChecked():
                d.pushButton_checkable_filtering_geometric_predicates.setChecked(True)
            d.comboBox_filtering_geometric_predicates.deselectAllOptions()  # setCheckedItems only ticks
            d.comboBox_filtering_geometric_predicates.setCheckedItems(predicates)
            d.pushButton_checkable_filtering_buffer_value.setChecked(bool(buffer))
            d.mQgsDoubleSpinBox_filtering_buffer_value.setValue(buffer)

            def ready():
                filtering = app().PROJECT_LAYERS[layer(source).id()]['filtering']
                seen = {'source features': len(d.get_current_features()[0] or []),
                        'targets': sorted(d.get_layers_to_filter() or []),
                        'predicates': sorted(filtering.get('geometric_predicates') or []),
                        'has_buffer_value': filtering.get('has_buffer_value'),
                        'buffer shown': d.mQgsDoubleSpinBox_filtering_buffer_value.value()}
                STATE['waiting'] = seen
                return (seen['source features'] == len(chosen) and seen['targets'] == [layer(target).id()]
                        and seen['predicates'] == sorted(predicates)
                        and bool(seen['has_buffer_value']) == bool(buffer)
                        and (not buffer or abs(seen['buffer shown'] - buffer) < 1e-6))
            return settled(2.0, ready)

        def run():
            iface.messageBar().clearWidgets()
            dock().launchTaskEvent(False, 'filter')
            return settled()

        def verify(title=title, predicates=predicates, buffer=buffer, wanted=wanted):
            kept = names(layer(target))
            subset = layer(target).subsetString()
            check(f'{label}, dock: {title}', kept == wanted, (sorted(kept), subset[:300]))
            if predicates == ['BBOX'] and not buffer:
                check(f'{label}, dock: BBOX never the box of the union', bool(subset) and 'between' not in kept,
                      (sorted(kept), subset[:300]))
            if label == 'PostGIS' and 'BBOX' in predicates:
                check(f'{label}, dock: BBOX is the index operator, row by row', ' && ' in subset
                      and 'ST_Union' not in subset, subset[:400])

        def unfilter():
            # For a few seconds after a filter or an unfilter the dock puts back what it had: wait before choosing.
            dock().launchTaskEvent(False, 'unfilter')
            return settled(3.5, lambda: layer(target).subsetString() == '')

        def unfiltered():
            check(f'{label}, dock: Unfilter gives every target back', names(layer(target)) == set(TARGETS)
                  and names(layer(source)) == set(SOURCES), (layer(target).subsetString()[:200],
                                                             layer(source).subsetString()[:200]))
        for step in (select, run, verify, unfilter, unfiltered):
            step.__name__ = f"{step.__name__}_{source}_{number}_{'_'.join(predicates)}_{int(buffer)}"
        steps += [select, run, verify, unfilter, unfiltered]
    return steps


def cross_step(label, source, target):
    """The cross engine on the same layers, through the public API."""

    def cross():
        operations = importlib.import_module(f'{PACKAGE}.adapters.public_api.operations')
        vector, around = layer(source), layer(target)
        for title, predicates, buffer, wanted, chosen in CASES:
            operations.clear_filters([around])
            vector.selectByExpression(selection(chosen))
            report = operations.cross_filter(vector, [around], predicates=tuple(predicates), buffer=buffer,
                                             selected_only=True)
            kept = names(around)
            check(f'{label}, cross filter: {title}', not report.error and kept == wanted,
                  (sorted(kept), report.error, around.subsetString()[:200]))
            if predicates == ['BBOX'] and not buffer:
                check(f'{label}, cross filter: BBOX never the box of the union',
                      bool(around.subsetString()) and 'between' not in kept, sorted(kept))
        vector.removeSelection()
        operations.clear_filters([around])
        check(f'{label}, cross filter: clear_filters gives every target back', names(around) == set(TARGETS),
              around.subsetString()[:200])
        return settled(1.0)

    cross.__name__ = f'cross_{source}'
    return cross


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
