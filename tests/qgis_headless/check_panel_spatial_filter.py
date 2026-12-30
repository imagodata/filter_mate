# -*- coding: utf-8 -*-
"""The spatial filter of a panel in a real QGIS with its GUI (Xvfb): it filters as FILTERING, and leaves FILTERING
alone (design of the composite panels, PR 3; same harness as check_native_entry.py).

    docker run --init --rm -m 3g -v "$PWD:/src:ro" qgis/qgis:ltr bash -c \\
        'dbus-run-session -- xvfb-run -a -s "-screen 0 1600x1000x24" qgis --nologo --noversioncheck --lang en \\
         --profiles-path /tmp/profiles --code /src/tests/qgis_headless/check_panel_spatial_filter.py'

``FM_ONLY=editor`` runs the height of the editor alone (run it with a screen of 1366x768); ``FM_ONLY=switch`` (or
``switch-filtering``) runs the project changed during a pass alone (or during a FILTERING filter, as a baseline that
runs on main too), ``FM_ONLY=removed`` the project cleared at every moment of a pass and the layers removed while the
worker calls them; with ``FM_PG`` (as
``check_bbox_predicate.py``) the steps of the stores run on PostGIS too.

Per store (GeoPackage, SpatiaLite, PostGIS when given), three layers: POP (two squares), MRO (small squares in
them), BAT (the targets of check_native_entry.py and buildings in the MRO):

1. A pass with two targets (the engine's parallel workers) writes no row of FILTERING's history, and FILTERING's
   Filter, Unfilter and Reset wait while a pass runs. The filters of the dock and of the panels are one history
   (2026-12-18): FILTERING's Undo then takes the pass back, every layer as before it, and its Redo gives it back.
2. Parity: the west square, Intersect and a buffer of 200 m through FILTERING (the dock) then through a panel: the
   same features on the source and the targets; FILTERING's widgets and PROJECT_LAYERS unchanged.
3. A field condition on BAT then a spatial filter of BAT: with the combination « — » the spatial filter replaces
   the filter of BAT, and the panel records only what BAT holds; with AND both stay.
4. Cascade POP then MRO: MRO's list proposes the MRO of the chosen POP only, and another can be chosen after
   Filtrer; Undo, Redo and Unfilter put every layer back.
5. A failing step (a target made editable during the pass): every layer back, no Undo step.
6. A FILTERING filter on BAT before the panel, the project saved and reopened: Unfilter puts it back; a layer
   changed since is left as is, and said.
7. A 5.1.5 project with a ``cross`` panel opens converted and filters the features the spatial list chose.

Then, once: a spatial filter beside the list of its layer starts from what the list chooses, and shows no selector
of its own (``FM_ONLY=reads`` runs it alone).

Then the passes a turn of the agent asks, with « Filter directly »: they wait for its end, run in it, and its Undo
takes them back, gives the panels back in their order and leaves those the user made meanwhile (``FM_ONLY=turn`` runs
them alone; ``FM_ONLY=order``, a widget the agent moves in its panel, then one a layout session moves; ``FM_ONLY=page``, a panel it puts on the dashboard
page and the tiles of that page; ``FM_ONLY=single``, the picker of one feature).
A layer the user protected from the agent keeps its filter whatever the agent asks of the panels, and the user filters
it from the same panel (``FM_ONLY=protected`` runs it alone).

On the GeoPackage store only: the use-time row with real widgets (a pick in the single picker with the mouse and
the keyboard, a clear, a refill, typing; the ticks of the list; a typed expression), the list of a memory source
after a pass, the agent's panel, what the runner checks of check_modules_workflow.py became (one step of Undo, a
removed row, a canceled pass, a missing source, an editing target, rows turned off, a project changed during a
pass), and the height of the editor of a spatial filter on its screen.

Prints one PASS / FAIL / SKIP / INFO line per check; QGIS exits with 1 when one failed.
"""
import copy
import faulthandler
import importlib
import inspect
import json
import logging
import os
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time
import traceback

from qgis.core import (
    Qgis, QgsApplication, QgsDataSourceUri, QgsFeature, QgsGeometry, QgsProject, QgsRectangle, QgsVectorFileWriter,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QPoint, QSettings, Qt, QTimer
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication, QComboBox, QDialogButtonBox, QMessageBox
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
ONLY = os.environ.get('FM_ONLY', '')
STEP_TIMEOUT = float(os.environ.get('FM_STEP_TIMEOUT', '90'))
STORE_833 = ('pop_gpkg', 'mro_gpkg', 'bat_gpkg')  # the layers taken away during a filter (#833)
MOMENTS_833 = 12
STATE = {'results': [], 'errors': [], 'started': time.time(), 'stores': {}, 'modals': []}
project = QgsProject.instance()

X0, Y0, UNIT = 700000.0, 6600000.0, 100.0
BUFFER = 2 * UNIT
POP = {'west': [(0, 0), (1, 0), (1, 1), (0, 1)], 'east': [(10, 0), (11, 0), (11, 1), (10, 1)]}
MRO = {'mro_w1': [(0.1, 0.1), (0.4, 0.1), (0.4, 0.4), (0.1, 0.4)],
       'mro_w2': [(0.6, 0.6), (0.9, 0.6), (0.9, 0.9), (0.6, 0.9)],
       'mro_e1': [(10.2, 0.2), (10.5, 0.2), (10.5, 0.5), (10.2, 0.5)]}
BAT = {'triangle': [(0.8, 2), (2, 2), (2, 0.8)],
       'touching_square': [(1, 0), (2, 0), (2, 1), (1, 1)],
       'between': [(5, 0), (6, 0), (6, 1), (5, 1)],
       'near_square': [(2.6, -1.9), (2.9, -1.9), (2.9, -1.6), (2.6, -1.6)],
       'bat_w1': [(0.15, 0.15), (0.3, 0.15), (0.3, 0.3), (0.15, 0.3)],
       'bat_w2': [(0.65, 0.65), (0.8, 0.65), (0.8, 0.8), (0.65, 0.8)],
       'bat_e1': [(10.25, 0.25), (10.4, 0.25), (10.4, 0.4), (10.25, 0.4)]}
SHAPES = {'pop': POP, 'mro': MRO, 'bat': BAT}
WEST_ONLY = "\"name\" IN ('west')"
EAST_ONLY = "\"name\" IN ('east')"


def _show_exception(type_, value, tb, msg=None, messagebar=False, level=None):
    """qgis.utils.showException opens a modal dialog that would block the run: record and print instead."""
    text = ''.join(traceback.format_exception(type_, value, tb)).strip()
    STATE['errors'].append(f"{msg or ''} {text.splitlines()[-1] if text else value}".strip())
    print(f"   [Python exception] {msg or ''}\n{text}", flush=True)


qgis.utils.showException = _show_exception
QTimer.singleShot(25 * 60 * 1000, lambda: (print('FAIL   watchdog: not finished in 25 minutes', flush=True),
                                           os._exit(2)))


def _on_log(message, tag, level):
    if tag == 'Python error' or (tag == 'FilterMate' and level == Qgis.MessageLevel.Critical):
        STATE['errors'].append(f"[{tag}] {message[:300]}")


QgsApplication.messageLog().messageReceived.connect(_on_log)


def _answer_modals():
    """A modal box would block the run: note its text and answer Cancel (or No). The dialog of layers in edit mode
    that run_native_filter shows is one of them."""
    box = QApplication.activeModalWidget()
    if not isinstance(box, QMessageBox) or getattr(box, '_fm_seen', False):
        return
    box._fm_seen = True
    STATE['modals'].append(box.text())
    print(f"   [modal answered Cancel] {box.text()[:160]!r}", flush=True)
    roles = {box.buttonRole(button): button for button in box.buttons()}
    button = next((roles[role] for role in (QMessageBox.ButtonRole.RejectRole, QMessageBox.ButtonRole.NoRole)
                   if role in roles), None)
    (button.click if button is not None else box.reject)()


MODALS = QTimer()
MODALS.setInterval(100)
MODALS.timeout.connect(_answer_modals)
MODALS.start()


def check(name, condition, detail=''):
    STATE['results'].append(bool(condition))
    print(f"{'PASS' if condition else 'FAIL'}   {name}" + (f"  -- {str(detail)[:600]}" if not condition else ''),
          flush=True)
    return bool(condition)


def info(text):
    print(f"INFO   {text}", flush=True)


def app():
    return qgis.utils.plugins[PACKAGE].app


def dock():
    return app().dockwidget


def controller():
    return dock()._fm_modules


def module(name):
    return importlib.import_module(f'{PACKAGE}.{name}')


def runner():
    return module('adapters.modules.runner')


def layer(name):
    found = project.mapLayersByName(name)
    return found[0] if found else None


def names(name):
    return {feature['name'] for feature in layer(name).getFeatures()}


def subsets(*layer_names):
    return {name: layer(name).subsetString() for name in layer_names}


def changed(expected, now):
    """The layers whose filter is not the one expected, both cut short: what a failed check shows of them."""
    return {name: (expected.get(name, '')[:80], now.get(name, '')[:80]) for name in sorted(set(expected) | set(now))
            if expected.get(name) != now.get(name)}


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


def later(seconds):
    """Condition: ``seconds`` have passed (Qt runs meanwhile: late reports of a picker, timers)."""
    end = time.time() + seconds
    return lambda: time.time() > end


# --- the layers ------------------------------------------------------------------------------------------------

def polygon(points):
    ring = ', '.join(f"{X0 + x * UNIT:.1f} {Y0 + y * UNIT:.1f}" for x, y in points + points[:1])
    return f"POLYGON(({ring}))"


def memory(shapes, name='m', key=False):
    made = QgsVectorLayer('Polygon?crs=EPSG:2154&field=name:string&field=n:integer'
                          + ('&field=id:integer' if key else ''), name, 'memory')
    features = []
    for number, (shape, points) in enumerate(shapes.items(), 1):
        feature = QgsFeature(made.fields())
        feature.setGeometry(QgsGeometry.fromWkt(polygon(points)))
        feature.setAttributes([shape, number] + ([number] if key else []))
        features.append(feature)
    made.dataProvider().addFeatures(features)
    made.updateExtents()
    return made


def geopackage_store(work):
    layers = []
    for kind in ('pop', 'mro', 'bat'):
        name = f'{kind}_gpkg'
        path = os.path.join(work, name + '.gpkg')
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName = 'GPKG'
        options.layerName = name
        QgsVectorFileWriter.writeAsVectorFormatV3(memory(SHAPES[kind]), path, project.transformContext(), options)
        layers.append(QgsVectorLayer(f"{path}|layername={name}", name, 'ogr'))
    return layers


def spatialite_store(work):
    """A native SpatiaLite database (provider ``spatialite``); None when mod_spatialite cannot be loaded."""
    path = os.path.join(work, 'panel.sqlite')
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
    for kind in ('pop', 'mro', 'bat'):
        table = f'{kind}_sqlite'
        conn.execute(f'CREATE TABLE {table} (pk INTEGER PRIMARY KEY, name TEXT, n INTEGER)')
        conn.execute(f"SELECT AddGeometryColumn('{table}', 'geom', 2154, 'POLYGON', 'XY')")
        conn.executemany(f'INSERT INTO {table} (name, n, geom) VALUES (?, ?, GeomFromText(?, 2154))',
                         [(name, number, polygon(points))
                          for number, (name, points) in enumerate(SHAPES[kind].items(), 1)])
        conn.execute(f"SELECT CreateSpatialIndex('{table}', 'geom')")
    conn.commit()
    conn.close()
    return [QgsVectorLayer(f"dbname='{path}' table=\"{kind}_sqlite\" (geom)", f'{kind}_sqlite', 'spatialite')
            for kind in ('pop', 'mro', 'bat')]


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
    layers = []
    for kind in ('pop', 'mro', 'bat'):
        table = f'{kind}_pg'
        sql(f'DROP TABLE IF EXISTS public.{table} CASCADE')
        sql(f'CREATE TABLE public.{table} (id serial PRIMARY KEY, name text, n integer, geom geometry(Polygon, 2154))')
        rows = ', '.join(f"('{name}', {number}, ST_GeomFromText('{polygon(points)}', 2154))"
                         for number, (name, points) in enumerate(SHAPES[kind].items(), 1))
        sql(f'INSERT INTO public.{table} (name, n, geom) VALUES {rows}')
        sql(f'CREATE INDEX ON public.{table} USING GIST (geom); ANALYZE public.{table}')
        uri = QgsDataSourceUri(PG)
        uri.setDataSource('public', table, 'geom', '', 'id')
        layers.append(QgsVectorLayer(uri.uri(False), table, 'postgres'))
    return layers


def touching(chosen, of, kind, buffer=0.0):
    """The names of ``kind``'s shapes that intersect the shapes ``chosen`` of ``of`` (buffered): what a spatial
    filter with Intersect keeps."""
    zone = QgsGeometry.unaryUnion([QgsGeometry.fromWkt(polygon(SHAPES[of][name])) for name in chosen])
    if buffer:
        zone = zone.buffer(buffer, 5)
    return {name for name, points in SHAPES[kind].items() if QgsGeometry.fromWkt(polygon(points)).intersects(zone)}


# --- the panels -------------------------------------------------------------------------------------------------

def key_of(name, shape):
    """The key a panel keeps for the feature ``shape`` of the layer ``name`` (its key field, as rows.create_row
    chooses it)."""
    vector = layer(name)
    key = module('adapters.qgis.source_capability_probe').stable_key_for_layer(vector).name
    whole = vector.clone()  # whatever filters the layer now
    whole.setSubsetString('')
    try:
        return next(whole.getFeatures(f"\"name\" = '{shape}'"))[key]
    finally:
        whole.deleteLater()


def spatial(source, targets, chosen=(), mode='multiple_selection', expression='name', **settings):
    """The description of a spatial row for ``panel``: ``chosen`` are names of features of ``source``."""
    return ('spatial', source, dict(mode=mode, expression=expression, targets=[layer(t).id() for t in targets],
                                    settings=dict(geometric_predicates=['Intersect'], **settings)),
            dict(chosen=[key_of(source, shape) for shape in chosen]))


def panel(title, specs):
    """A panel of the rows ``specs`` (kind, layer name, arguments of rows.create_row, values set after), saved and
    shown; its id."""
    rows, model = module('adapters.modules.rows'), module('core.modules.model')
    modules = controller().modules()
    made = model.make_module(modules, title)
    modules = model.with_module(modules, made)
    for kind, layer_name, arguments, values in specs:
        row = rows.create_row(modules, made['id'], kind, layer=layer(layer_name).id(), **arguments)
        modules = model.with_row(modules, made['id'], dict(row, **values))
    controller().save(modules)
    dock()._fm_sections.open_section(model.section_key(made['id']))
    return made['id']


def stored(module_id):
    return next((item for item in controller().modules() if item['id'] == module_id), None)


def row_of(module_id, number=0):
    return stored(module_id)['rows'][number]


def control_of(module_id, number=0):
    tab = controller().tab(module_id)
    return tab.control(tab.widgets()[number]['id'])


def status(module_id):
    return controller().tab(module_id)._status.text()


def registered(*layer_names):
    """The layers are in the project, and known to FilterMate."""
    return all(layer(name) is not None and layer(name).id() in app().PROJECT_LAYERS for name in layer_names)


def over():
    c = controller()
    return c._pass is None and c._feedback is None and not runner().pass_running()


def run(module_id, command):
    """Filtrer (asynchronous: the pass ends on its native tasks), Unfilter, Undo or Redo of a panel."""
    return controller().run(module_id, command, confirmed=True)


def remove(module_id):
    """The panel goes, its filter with it."""
    if stored(module_id) is not None:
        controller().delete(module_id)


def undo_steps(module_id):
    history = module('core.services.cross_filter_service').get_cross_filter_service().history
    return len(history.undo_stack(module('core.modules.model').history_key(module_id)))


def history_rows(layer_names):
    """The rows of FILTERING's history (fm_subset_history of the FilterMate database) for these layers."""
    path, uuid = app().db_file_path, app().project_uuid
    ids = [layer(name).id() for name in layer_names]
    conn = sqlite3.connect(path)
    try:
        return conn.execute(f"SELECT COUNT(*) FROM fm_subset_history WHERE fk_project = ? AND layer_id IN "
                            f"({', '.join('?' * len(ids))})", [uuid] + ids).fetchone()[0]
    finally:
        conn.close()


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


def message_texts():
    return [f"{item.title()} {item.text()}" for item in iface.messageBar().items()]


# --- FILTERING through the dock --------------------------------------------------------------------------------

def set_targets(target_names):
    model = dock().checkableComboBoxLayer_filtering_layers_to_filter.model()
    for row in range(model.rowCount()):
        item = model.item(row)
        wanted = any(item.text().startswith(name + ' [') for name in target_names)
        item.setCheckState(Qt.CheckState.Checked if wanted else Qt.CheckState.Unchecked)
    button = dock().pushButton_checkable_filtering_layers_to_filter
    if not button.isChecked():
        button.setChecked(True)


def pick(source):
    """FILTERING's current layer is ``source`` (generator)."""
    combo = dock().comboBox_filtering_current_layer
    combo.setLayer(layer(source))
    asked = {'at': time.time()}

    def picked():
        # Just after the dock opens it may put back the layer it opened on: pick again, as a user would.
        current = dock().current_layer
        if current is not None and current.name() == source:
            return True
        if time.time() - asked['at'] > 3.0:
            others = [found for found in project.mapLayers().values() if found.name() != source
                      and isinstance(found, QgsVectorLayer)]
            if others:
                combo.setLayer(others[0])
            combo.setLayer(layer(source))
            asked['at'] = time.time()
        return False
    yield settled(3.0, picked)


def dock_choose(source, expression, targets, buffer):
    """FILTERING set as a user sets it: ``source`` current, a custom selection, its targets, Intersect, a buffer
    (generator)."""
    yield from pick(source)
    d = dock()
    d.mGroupBox_exploring_custom_selection.setChecked(True)
    d.mFieldExpressionWidget_exploring_custom_selection.setExpression(expression)
    set_targets(targets)
    if not d.pushButton_checkable_filtering_geometric_predicates.isChecked():
        d.pushButton_checkable_filtering_geometric_predicates.setChecked(True)
    d.comboBox_filtering_geometric_predicates.deselectAllOptions()  # setCheckedItems only ticks
    d.comboBox_filtering_geometric_predicates.setCheckedItems(['Intersect'])
    d.pushButton_checkable_filtering_buffer_value.setChecked(bool(buffer))
    d.mQgsDoubleSpinBox_filtering_buffer_value.setValue(buffer)

    def ready():
        filtering = app().PROJECT_LAYERS[layer(source).id()]['filtering']
        STATE['waiting'] = {'source features': len(d.get_current_features()[0] or []),
                            'targets': sorted(d.get_layers_to_filter() or []),
                            'predicates': filtering.get('geometric_predicates')}
        return (STATE['waiting']['source features'] == 1
                and STATE['waiting']['targets'] == sorted(layer(t).id() for t in targets)
                and STATE['waiting']['predicates'] == ['Intersect'])
    yield settled(2.0, ready)


def dock_task(name, condition=lambda: True):
    """FILTERING's Filter, Unfilter, Undo... as its buttons launch them, FILTERING open (generator)."""
    iface.messageBar().clearWidgets()
    try:
        dock()._fm_sections.open_section('filtering')
    except Exception:
        pass
    controller().section_opened('filtering')  # its buttons act on FILTERING, not on the panel last shown
    if controller().owns_actions():
        info(f'FILTERING\'s {name}: a panel still owns the buttons')
    dock().launchTaskEvent(False, name)
    yield settled(3.0, condition)


def panel_settings(filtering):
    """FILTERING's settings of a layer in the words of a spatial row: what FILTERING does with them."""
    settings = {key: filtering[key] for key in ('geometric_predicates', 'buffer_type', 'buffer_segments')
                if key in filtering}
    settings['buffer_value'] = float(filtering.get('buffer_value') or 0.0) if filtering.get('has_buffer_value') else 0.0
    if filtering.get('has_combine_operator'):
        settings['source_layer_combine_operator'] = filtering.get('source_layer_combine_operator') or ''
        settings['other_layers_combine_operator'] = filtering.get('other_layers_combine_operator') or ''
    return settings


# --- the steps of a store -----------------------------------------------------------------------------------------

def store_steps(label, pop, mro, bat):
    everything = (pop, mro, bat)
    west_bat = touching(['west'], 'pop', 'bat', BUFFER)

    def clean():
        for name in everything:
            if layer(name).isEditable():
                layer(name).rollBack()
            layer(name).setSubsetString('')

    def history_and_refusals():
        """Item 3 and 4: a pass with two targets writes nothing into FILTERING's history; FILTERING waits."""
        clean()
        yield settled(1.0)
        before_rows = history_rows(everything)
        before = subsets(*everything)
        panel_id = panel('History ' + label, [spatial(pop, [mro, bat], ['west'], buffer_value=BUFFER)])
        yield settled(1.0)
        tasks_before = dict(app().appTasks)
        run(panel_id, 'filter')
        running = runner().pass_running()
        refused = {}
        for name in ('filter', 'unfilter', 'reset'):
            iface.messageBar().clearWidgets()
            app().manage_task(name)
            refused[name] = (app().appTasks.get(name) is tasks_before.get(name),
                             any('Wait for filtering to finish' in text for text in message_texts()))
        check(f'{label}: while a pass runs, FILTERING refuses Filter, Unfilter and Reset, and says to wait',
              running and all(same and said for same, said in refused.values()), (running, refused))
        yield settled(1.5, over)
        check(f'{label}: the pass with two targets (parallel workers) filters the source and both targets',
              not stored(panel_id) is None and set(stored(panel_id)['applied']) == {layer(n).id() for n in everything}
              and names(pop) == {'west'} and names(mro) == touching(['west'], 'pop', 'mro', BUFFER)
              and names(bat) == west_bat, (status(panel_id), names(pop), names(mro), names(bat)))
        after_rows = history_rows(everything)
        check(f'{label}: no row of FILTERING\'s history from the pass', after_rows == before_rows,
              (before_rows, after_rows))
        held = subsets(*everything)
        steps = undo_steps(panel_id)
        yield from pick(pop)
        # One history (2026-12-18, n° 9): the newest step is the panel's pass, FILTERING's Undo takes it
        yield from dock_task('undo', lambda: over() and undo_steps(panel_id) == steps - 1)
        check(f'{label}: FILTERING\'s Undo takes the pass back (one history): every layer as before the pass',
              subsets(*everything) == before and undo_steps(panel_id) == steps - 1,
              (changed(before, subsets(*everything)), undo_steps(panel_id), steps))
        yield from dock_task('redo', lambda: over() and undo_steps(panel_id) == steps)
        check(f'{label}: FILTERING\'s Redo gives the pass back', subsets(*everything) == held
              and undo_steps(panel_id) == steps, (changed(held, subsets(*everything)), undo_steps(panel_id), steps))
        run(panel_id, 'unfilter')
        yield settled(1.0, over)
        remove(panel_id)
        clean()
        yield settled(1.0)

    seen = {}

    def parity():
        """(a) The same choice and settings through FILTERING and through a panel: the same features."""
        clean()
        yield from dock_choose(pop, WEST_ONLY, [bat], BUFFER)
        yield from dock_task('filter')
        seen['pop'], seen['bat'] = names(pop), names(bat)
        check(f'{label}, FILTERING: the west square with a buffer keeps what it always kept',
              seen['pop'] == {'west'} and seen['bat'] == west_bat, (seen, layer(bat).subsetString()[:200]))
        seen['settings'] = copy.deepcopy(app().PROJECT_LAYERS[layer(pop).id()]['filtering'])
        yield from dock_task('unfilter', lambda: not layer(pop).subsetString() and not layer(bat).subsetString())
        seen['filtering'] = filtering_seen()
        settings = panel_settings(seen['settings'])
        info(f'{label}: FILTERING\'s settings as a panel keeps them: {settings}')
        panel_id = panel('Parity ' + label, [('spatial', pop, dict(mode='multiple_selection', expression='name',
                                                                   targets=[layer(bat).id()], settings=settings),
                                              dict(chosen=[key_of(pop, 'west')]))])
        yield settled(1.0)
        run(panel_id, 'filter')
        yield settled(1.5, over)
        check(f'{label}, panel: the same features as FILTERING, on the source and the targets',
              names(pop) == seen['pop'] and names(bat) == seen['bat'] and not status(panel_id).startswith('Save'),
              (names(pop), names(bat), status(panel_id), layer(bat).subsetString()[:200]))
        check(f'{label}, panel: FILTERING left as it was (its widgets, PROJECT_LAYERS)', filtering_seen() == seen['filtering'],
              'changed')
        run(panel_id, 'unfilter')
        yield settled(1.0, over)
        check(f'{label}, panel: Unfilter gives the layers back', not layer(pop).subsetString()
              and not layer(bat).subsetString(), subsets(pop, bat))
        remove(panel_id)
        yield settled(1.0)

    def field_then_spatial():
        """Item 2: a field condition on BAT, then a spatial filter of BAT with « — » (replace) and with AND."""
        conditions = module('core.agent.widgets').conjuncts
        results = {}
        for operator in ('', 'AND'):
            clean()
            low, high = 3, 7  # between .. bat_e1 (n is the place in BAT, from 1)
            panel_id = panel(f'Field then spatial {operator or "replace"} {label}', [
                ('range', bat, dict(field='n'), dict(low=low, high=high)),
                spatial(pop, [bat], ['west'], buffer_value=BUFFER, other_layers_combine_operator=operator)])
            yield settled(1.0)
            run(panel_id, 'filter')
            yield settled(1.5, over)
            entry = stored(panel_id)['applied'].get(layer(bat).id(), {})
            ranged = {name for number, name in enumerate(BAT, 1) if low <= number <= high}
            results[operator] = dict(kept=names(bat), subset=layer(bat).subsetString()[:300],
                                     conditions=entry.get('conditions'), status=status(panel_id))
            info(f'{label}: range then spatial with operator {operator or "—"}: {results[operator]}')
            held = conditions(layer(bat).subsetString())
            if operator == '':
                check(f'{label}: « — » replaces the filter of BAT, the range included (spec: « — » = replace)',
                      names(bat) == west_bat, results[operator])
            else:
                check(f'{label}: AND keeps the range and the spatial filter', names(bat) == west_bat & ranged,
                      results[operator])
            check(f'{label}, « {operator or "—"} »: the panel records on BAT only the conditions BAT holds',
                  all(part in held for part in entry.get('conditions') or ()), (entry.get('conditions'), held))
            run(panel_id, 'unfilter')
            yield settled(1.0, over)
            check(f'{label}, « {operator or "—"} »: Unfilter gives BAT back', not layer(bat).subsetString(),
                  layer(bat).subsetString())
            remove(panel_id)
            yield settled(1.0)

    cascade = {}

    def cascade_and_history():
        """(b) and (c): POP then MRO; MRO's list proposes the MRO of the chosen POP; Undo, Redo, Unfilter."""
        clean()
        panel_id = cascade['id'] = panel('Cascade ' + label, [spatial(pop, [mro], ['west']),
                                                              spatial(mro, [bat], ['mro_w1'])])
        yield settled(1.0)
        run(panel_id, 'filter')
        yield settled(1.5, over)
        first = subsets(*everything)
        check(f'{label}, cascade: POP then MRO filter in their order', names(pop) == {'west'}
              and names(mro) == {'mro_w1'} and names(bat) == touching(['mro_w1'], 'mro', 'bat'),
              (names(pop), names(mro), names(bat), status(panel_id)))
        control = control_of(panel_id, 1)
        listing = {}

        def listed():
            read = control.control.currentLayer()
            widget = control.control.list_widgets.get(read.id()) if read is not None else None
            if widget is None:
                return False
            listing['widget'], listing['layer'] = widget, read
            listing['names'] = {widget.item(n).text() for n in range(widget.count())}
            return widget.count() > 0
        yield listed
        check(f'{label}, cascade: MRO\'s list proposes the MRO of the chosen POP, those MRO kept not alone',
              listing.get('names') == {'mro_w1', 'mro_w2'} and listing.get('layer') is not layer(mro),
              (listing.get('names'), listing.get('layer')))
        # Re-choosing after Filtrer, with the mouse: mro_w1 unticked, mro_w2 ticked.
        control.selection.setChecked(True)
        yield later(0.3)
        widget = listing.get('widget')
        clicked = []
        for shape in ('mro_w1', 'mro_w2'):
            item = next((widget.item(n) for n in range(widget.count()) if widget.item(n).text() == shape), None)
            if item is not None:
                widget.scrollToItem(item)
                QTest.mouseClick(widget.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                                 widget.visualItemRect(item).center())
                clicked.append(shape)
                yield later(0.6)
        yield settled(1.0)
        check(f'{label}, cascade: another MRO is chosen after Filtrer with the mouse, and saved',
              clicked == ['mro_w1', 'mro_w2'] and row_of(panel_id, 1)['chosen'] == [key_of(mro, 'mro_w2')],
              (clicked, row_of(panel_id, 1)['chosen']))
        run(panel_id, 'filter')
        yield settled(1.5, over)
        second = subsets(*everything)
        check(f'{label}, cascade: filtered again on the MRO chosen after the first Filtrer',
              names(mro) == {'mro_w2'} and names(bat) == touching(['mro_w2'], 'mro', 'bat') and undo_steps(panel_id) == 2,
              (names(mro), names(bat), undo_steps(panel_id), status(panel_id)))
        run(panel_id, 'undo')
        yield settled(1.0, over)
        check(f'{label}: Undo puts every layer back as the first pass left them', subsets(*everything) == first,
              (first, subsets(*everything)))
        run(panel_id, 'undo')
        yield settled(1.0, over)
        check(f'{label}: Undo again puts every layer back as before the panel',
              all(not text for text in subsets(*everything).values()), subsets(*everything))
        run(panel_id, 'redo')
        yield settled(1.0, over)
        run(panel_id, 'redo')
        yield settled(1.0, over)
        check(f'{label}: Redo twice gives the second pass back', subsets(*everything) == second,
              (second, subsets(*everything)))
        run(panel_id, 'unfilter')
        yield settled(1.0, over)
        check(f'{label}: Unfilter puts every layer back', all(not text for text in subsets(*everything).values())
              and not stored(panel_id)['applied'], subsets(*everything))

    def failing_step():
        """(f) A target made editable while the pass runs: every layer back, no step of Undo, the panel says why."""
        panel_id = cascade['id']
        clean()
        yield settled(1.0)
        steps = undo_steps(panel_id)
        before = subsets(*everything)
        STATE['modals'].clear()
        run(panel_id, 'filter')
        layer(bat).startEditing()  # BAT is the target of the second step: its launch asks about the edits
        yield settled(1.5, over)
        check(f'{label}: a step that cannot run puts every layer back, with no step of Undo',
              subsets(*everything) == before and undo_steps(panel_id) == steps and status(panel_id),
              (subsets(*everything), undo_steps(panel_id), status(panel_id), STATE['modals'][:1]))
        info(f'{label}: what the panel says when a target was made editable meanwhile: {status(panel_id)!r}; '
             f'asked: {[text[:80] for text in STATE["modals"]]}')
        layer(bat).rollBack()
        # The target of the last step made editable while the task of that step runs: right after its launch, as
        # polling every 250 ms often saw the task of a small store over already (2026-12-10, on the base too).
        launch, launched = app().run_native_filter, []

        def editing_after_the_last_launch(*args, **kwargs):
            started = launch(*args, **kwargs)
            launched.append(started)
            if len(launched) == 2 and started is True:
                layer(bat).startEditing()
            return started
        app().run_native_filter = editing_after_the_last_launch
        try:
            run(panel_id, 'filter')
            yield settled(1.5, over)
        finally:
            del app().run_native_filter
        check(f'{label}: the target of the last step is made editable while its task runs',
              launched == [True, True] and layer(bat).isEditable(), launched)
        info(f'{label}: the target of the running step made editable meanwhile: status {status(panel_id)!r}, '
             f'subsets {subsets(*everything)}, steps of Undo {undo_steps(panel_id) - steps}, '
             f'applied {sorted(stored(panel_id)["applied"])}')
        check(f'{label}: a target made editable during its own step: every layer back, and the refusal said',
              subsets(*everything) == before and 'refused' in status(panel_id) and undo_steps(panel_id) == steps,
              (subsets(*everything), status(panel_id), names(bat)))
        layer(bat).rollBack()
        if stored(panel_id)['applied']:
            run(panel_id, 'unfilter')
            yield settled(1.0, over)
        remove(panel_id)
        clean()
        yield settled(1.0)

    def reopened():
        """(d) A FILTERING filter on BAT before the panel; the project saved and reopened; Unfilter puts it back."""
        clean()
        yield from dock_choose(pop, EAST_ONLY, [bat], 0.0)
        yield from dock_task('filter')
        filtering_bat = layer(bat).subsetString()
        check(f'{label}: FILTERING filters BAT on the east square', names(bat) == touching(['east'], 'pop', 'bat'),
              (names(bat), filtering_bat[:200]))
        layer(pop).setSubsetString('')  # the source given back; BAT keeps FILTERING's filter
        panel_id = panel('Reopened ' + label, [spatial(pop, [bat], ['west'], buffer_value=BUFFER)])
        yield settled(1.0)
        run(panel_id, 'filter')
        yield settled(1.5, over)
        check(f'{label}: the panel replaces the filter of BAT (« — »)', names(bat) == west_bat, names(bat))
        path = os.path.join(tempfile.mkdtemp(prefix='fm_panel_'), f'panel_{label}.qgz')
        check(f'{label}: the project is saved', project.write(path))
        project.clear()
        yield settled(1.0)
        check(f'{label}: the project is reopened', project.read(path))
        yield settled(2.0, lambda: layer(bat) is not None and layer(bat).id() in app().PROJECT_LAYERS
                      and controller().tab(panel_id) is not None)
        run(panel_id, 'unfilter')
        yield settled(1.0, over)
        check(f'{label}: reopened, Unfilter puts back the FILTERING filter BAT had before the panel',
              layer(bat).subsetString() == filtering_bat and names(bat) == touching(['east'], 'pop', 'bat'),
              (layer(bat).subsetString()[:200], filtering_bat[:200], status(panel_id)))
        run(panel_id, 'filter')
        yield settled(1.5, over)
        changed = layer(bat).subsetString() + ' AND "n" > 0'
        layer(bat).setSubsetString(changed)  # someone else filtered BAT since
        run(panel_id, 'unfilter')
        yield settled(1.0, over)
        check(f'{label}: a layer changed since is left as is, and said', layer(bat).subsetString() == changed
              and bat in status(panel_id), (layer(bat).subsetString()[:200], status(panel_id)))
        remove(panel_id)
        clean()
        yield settled(1.0)

    def converted_cross():
        """(e) A 5.1.5 project with a ``cross`` panel opens converted and filters the features it chose."""
        clean()
        model, cross = module('core.modules.model'), module('core.modules.cross')
        made = model.make_module(controller().modules(), 'Cross 5.1.5 ' + label)
        key = module('adapters.qgis.source_capability_probe').stable_key_for_layer(layer(pop)).name
        row = cross.make_cross(dict(id=made['id'] + '.w1', kind='cross', layer_id=layer(pop).id(), layer_name=pop,
                                    title='POP', field=''), display='"name"', key=key,
                               targets=[dict(layer_id=layer(bat).id(), layer_name=bat, centroid=False)],
                               predicates=['Intersect'], buffer=0.0)
        row = dict(row, chosen=[key_of(pop, 'west')])
        entry = json.loads(model.dumps(controller().modules()))
        entry['modules'].append(dict(made, rows=[row]))
        project.writeEntry('FilterMate', 'modules', json.dumps(entry))  # as 5.1.5 wrote it
        path = os.path.join(tempfile.mkdtemp(prefix='fm_cross_'), f'cross_{label}.qgz')
        check(f'{label}: a project with a 5.1.5 spatial list is saved', project.write(path))
        project.clear()
        yield settled(1.0)
        project.read(path)
        yield settled(2.0, lambda: layer(bat) is not None and layer(bat).id() in app().PROJECT_LAYERS
                      and controller().tab(made['id']) is not None)
        converted = row_of(made['id'])
        check(f'{label}: the spatial list opens as a spatial filter choosing several features, with its choice',
              converted['kind'] == 'spatial' and converted['mode'] == 'multiple_selection'
              and converted['chosen'] == row['chosen'] and converted['expression'] == '"name"'
              and [t['layer_id'] for t in converted['targets']] == [layer(bat).id()]
              and converted['settings']['geometric_predicates'] == ['Intersect'], converted)
        dock()._fm_sections.open_section(model.section_key(made['id']))
        yield settled(1.0)
        run(made['id'], 'filter')
        yield settled(1.5, over)
        check(f'{label}: and filters the features the spatial list chose', names(pop) == {'west'}
              and names(bat) == touching(['west'], 'pop', 'bat'), (names(pop), names(bat), status(made['id'])))
        run(made['id'], 'unfilter')
        yield settled(1.0, over)
        remove(made['id'])
        clean()
        yield settled(1.0)

    steps = [history_and_refusals, parity, field_then_spatial, cascade_and_history, failing_step, reopened,
             converted_cross]
    named = []
    for step in steps:
        def each(step=step):
            return step()
        each.__name__ = f'{step.__name__}_{label}'
        named.append(each)
    return named


# --- the use-time row, the memory source, the agent, the runner checks (GeoPackage) ---------------------------------

def picker_parts(row):
    picker = row.control
    combo = picker.findChild(QComboBox)
    return picker, combo, combo.lineEdit()


def s_single_picker():
    """Item 5: the single picker of a spatial filter with real widgets: picks, a clear, refills, typing."""
    pop, mro, bat = 'pop_gpkg', 'mro_gpkg', 'bat_gpkg'
    for name in (pop, mro, bat):
        layer(name).setSubsetString('')
    panel_id = panel('Single', [spatial(mro, [bat], (), mode='single_selection')])
    yield settled(1.5)
    row = control_of(panel_id)
    picker, combo, edit = picker_parts(row)
    yield lambda: combo.count() >= 3
    check('single: the picker lists the features of its source', combo.count() >= 3, combo.count())
    saved = lambda: row_of(panel_id)['chosen']  # noqa: E731
    check('single: filled, the picker saves no choice', saved() == [], saved())
    # A pick with the mouse in the popup.
    QTest.mouseClick(combo, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(combo.width() - 8, combo.height() // 2))
    yield lambda: combo.view().isVisible()
    if not combo.view().isVisible():
        combo.showPopup()
        yield lambda: combo.view().isVisible()
    yield later(1.0)  # a combo ignores a release that comes within a double click of its popup opening
    view = combo.view()
    index = next((view.model().index(n, 0) for n in range(view.model().rowCount())
                  if view.model().index(n, 0).data() == 'mro_w2'), None)
    if index is not None:
        view.scrollTo(index)
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         view.visualRect(index).center())
    yield settled(1.0, lambda: saved() == [key_of(mro, 'mro_w2')])
    check('single: a pick with the mouse in the popup is saved', saved() == [key_of(mro, 'mro_w2')],
          (index is not None, saved(), picker.feature().attribute('name') if picker.feature().isValid() else None))
    # A pick with the keyboard: the line edit typed, its completer, Return.
    edit.setFocus()
    edit.selectAll()
    QTest.keyClicks(edit, 'mro_e')
    popup = edit.completer().popup() if edit.completer() is not None else None
    yield later(1.5)
    completer_shown = popup is not None and popup.isVisible()
    if completer_shown:
        QTest.keyClick(popup, Qt.Key.Key_Down)
        QTest.keyClick(popup, Qt.Key.Key_Return)
    else:  # the picker opens no completer: the arrows of its combo pick as well (by name: mro_w2 is the last)
        QTest.keyClick(combo, Qt.Key.Key_Escape)
        QTest.keyClick(combo, Qt.Key.Key_Up)
    # Saved after a pause of the keys: a QGIS that hangs for a second here was read just before it (2026-12-26)
    yield settled(1.0, lambda: saved() not in ([], [key_of(mro, 'mro_w2')]))
    info(f'single: keyboard pick through {"the completer" if completer_shown else "the arrows of the combo"}: '
         f'saved {saved()}, shown {edit.text()!r}')
    keyed = saved()
    check('single: a pick with the keyboard is saved', keyed and keyed != [key_of(mro, 'mro_w2')]
          and keyed == ([key_of(mro, 'mro_e1')] if completer_shown else keyed), (completer_shown, keyed, edit.text()))
    # Typing in the editable picker does not wipe the choice; nor leaving it.
    edit.setFocus()
    edit.selectAll()
    QTest.keyClicks(edit, 'mro')
    yield later(2.0)
    check('single: typing in the picker does not change the choice', saved() == keyed, (keyed, saved()))
    QTest.keyClick(edit, Qt.Key.Key_Escape)
    controller().tab(panel_id).setFocus()
    yield later(2.0)
    check('single: leaving the picker after typing does not change the choice', saved() == keyed, (keyed, saved()))
    # The program fills it again: no late null, no echo saved.
    row.refill()
    yield later(2.0)
    row.set_stage('')
    yield later(1.5)
    row.set_stage(None)
    yield later(2.0)
    check('single: a refill or a stage does not change the choice', saved() == keyed, (keyed, saved()))
    run(panel_id, 'filter')
    yield settled(1.5, over)
    yield later(2.0)
    check('single: a pass does not change the choice, and filters on it', saved() == keyed
          and len(names(mro)) == 1, (keyed, saved(), names(mro), status(panel_id)))
    run(panel_id, 'unfilter')
    yield settled(1.0, over)
    # A clear: the picker allows NULL, which its popup lists first (its line edit has no clear button).
    QTest.mouseClick(combo, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(combo.width() - 8, combo.height() // 2))
    yield lambda: combo.view().isVisible()
    yield later(1.0)
    view = combo.view()
    null = QgsApplication.nullRepresentation()
    shown = [view.model().index(n, 0).data() for n in range(view.model().rowCount())]
    index = next((view.model().index(n, 0) for n, text in enumerate(shown) if text in (null, None, '')), None)
    if index is not None:
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         view.visualRect(index).center())
    yield settled(1.0, lambda: saved() == [])
    check('single: a clear (NULL picked in its popup) is saved', saved() == [], (shown[:3], saved()))
    remove(panel_id)
    yield settled(1.0)


def s_list_and_expression():
    """Item 5: the list of several features (population, a tick) and a custom expression with real widgets."""
    mro, bat = 'mro_gpkg', 'bat_gpkg'
    panel_id = panel('List', [spatial(mro, [bat], ())])
    yield settled(1.0)
    row = control_of(panel_id)
    emitted = []
    row.changed.connect(emitted.append)
    row.refill()
    yield settled(1.0, lambda: row.control.currentLayer() is not None)
    check('list: its population emits no change', not emitted and row_of(panel_id)['chosen'] == [], emitted)
    row.selection.setChecked(True)
    yield later(0.3)
    widget = row.control.list_widgets[row.control.currentLayer().id()]
    item = next(widget.item(n) for n in range(widget.count()) if widget.item(n).text() == 'mro_e1')
    QTest.mouseClick(widget.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     widget.visualItemRect(item).center())
    yield settled(1.0, lambda: row_of(panel_id)['chosen'] == [key_of(mro, 'mro_e1')])
    check('list: a tick with the mouse is saved', row_of(panel_id)['chosen'] == [key_of(mro, 'mro_e1')],
          row_of(panel_id)['chosen'])
    remove(panel_id)
    yield settled(1.0)
    panel_id = panel('Expression', [spatial(mro, [bat], (), mode='custom_selection', expression='')])
    yield settled(1.0)
    row = control_of(panel_id)
    edit = row.control.findChild(QComboBox).lineEdit()
    edit.setFocus()
    typed = "\"name\" = 'mro_w1'"
    QTest.keyClicks(edit, typed)
    yield settled(1.0, lambda: row_of(panel_id)['expression'] == typed)
    check('expression: the typed expression is the choice, saved after its pause', row_of(panel_id)['expression'] == typed,
          row_of(panel_id)['expression'])
    run(panel_id, 'filter')
    yield settled(1.5, over)
    check('expression: and filters', names(mro) == {'mro_w1'} and names(bat) == touching(['mro_w1'], 'mro', 'bat'),
          (names(mro), names(bat), status(panel_id)))
    run(panel_id, 'unfilter')
    yield settled(1.0, over)
    remove(panel_id)
    yield settled(1.0)


def s_memory_source():
    """Item 5: after a pass the list of a memory source proposes the source as it was before the step (its clone)."""
    source = memory(POP, 'mem_pop', key=True)
    project.addMapLayer(source)
    yield settled(2.0, lambda: source.id() in app().PROJECT_LAYERS)
    panel_id = panel('Memory', [spatial('mem_pop', ['bat_gpkg'], ['west'])])
    yield settled(1.0)
    run(panel_id, 'filter')
    yield settled(1.5, over)
    check('memory source: the pass filters it and its target', names('mem_pop') == {'west'}
          and names('bat_gpkg') == touching(['west'], 'pop', 'bat'), (names('mem_pop'), status(panel_id)))
    row = control_of(panel_id)
    read = {}

    def listed():
        current = row.control.currentLayer()
        widget = row.control.list_widgets.get(current.id()) if current is not None else None
        read['layer'], read['names'] = current, ({widget.item(n).text() for n in range(widget.count())}
                                                 if widget is not None else None)
        return widget is not None and widget.count() > 0
    yield listed
    clone = read.get('layer')
    info(f'memory source: the list reads {"a clone" if clone is not source else "the source itself"}, '
         f'{clone.featureCount() if clone is not None else None} feature(s), proposes {read.get("names")}')
    check('memory source: after a pass the list proposes the source as it was before the step (clone with its '
          'features)', read.get('names') == {'west', 'east'}, (read.get('names'), clone is source))
    run(panel_id, 'unfilter')
    yield settled(1.0, over)
    remove(panel_id)
    project.removeMapLayer(source.id())
    yield settled(1.0)


def s_targets_ticked():
    """The layers to filter are ticked in the row of the panel, as FILTERING lists its own: every layer but the
    source, none ticked for a filter made without one (asked on 20/12/2026)."""
    pop, mro, bat = STATE['stores']['GeoPackage']
    panel_id = panel('Ticked', [spatial(pop, [], ['west'])])
    yield settled(1.0)
    row = control_of(panel_id)
    listed = row.targets.model()
    shown = [listed.item(n).text() for n in range(listed.rowCount())]
    offered = sorted((item.name() for item in project.mapLayers().values()
                      if isinstance(item, QgsVectorLayer) and item.isSpatial() and item.id() != layer(pop).id()),
                     key=str.casefold)
    check('targets: the row lists every vector layer with geometries but its source, none ticked',
          shown == offered and bat in shown and mro in shown and not row.targets.checkedItems(), (shown, offered))
    check('targets: with none ticked the row says to tick them',
          row.is_valid() and row.error.isVisible() and bool(row.error.text()) and row_of(panel_id)['targets'] == [],
          (row.is_valid(), row.error.text(), row_of(panel_id)['targets']))
    dock().grab().save(os.path.join(os.environ.get('FM_LAYOUT_GUI_WORK', tempfile.gettempdir()), 'targets_none.png'))
    run(panel_id, 'filter')
    yield settled(1.5, over)
    check('targets: with none ticked Filter filters nothing, the source neither',
          not layer(pop).subsetString() and not layer(bat).subsetString() and not layer(mro).subsetString(),
          (status(panel_id), subsets(pop, bat, mro)))
    view = row.targets.view()

    def click(name):
        box = view.visualRect(listed.index(shown.index(name), 0))
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(box.left() + 8, box.center().y()))

    row.targets.showPopup()
    yield settled(0.6)
    click(bat)
    yield settled(0.6)
    check('targets: while its list is open, what is ticked in it is not written yet',
          row.targets.checkedItems() == [bat] and row_of(panel_id)['targets'] == [], row_of(panel_id)['targets'])
    row.targets.hidePopup()
    yield settled(0.6)
    check('targets: the list closed, the layer ticked with the mouse is a target of the row, the row left as it is',
          [target['layer_id'] for target in row_of(panel_id)['targets']] == [layer(bat).id()]
          and control_of(panel_id) is row and row.is_valid() and not row.error.isVisible()
          and row.targets.checkedItems() == [bat],
          (row_of(panel_id)['targets'], control_of(panel_id) is row, row.error.text()))
    dock().grab().save(os.path.join(os.environ.get('FM_LAYOUT_GUI_WORK', tempfile.gettempdir()), 'targets_one.png'))
    run(panel_id, 'filter')
    yield settled(1.5, over)
    check('targets: Filter filters the source and the layer ticked, and no other',
          names(pop) == {'west'} and names(bat) == touching(['west'], 'pop', 'bat')
          and not layer(mro).subsetString(), (status(panel_id), names(pop), names(bat), layer(mro).subsetString()))
    row = control_of(panel_id)
    listed, view = row.targets.model(), row.targets.view()
    row.targets.showPopup()
    yield settled(0.6)
    click(bat)
    yield settled(0.6)
    row.targets.hidePopup()
    yield settled(0.6)
    check('targets: the last layer unticked, the row says again to tick them',
          row_of(panel_id)['targets'] == [] and control_of(panel_id).error.isVisible(),
          (row_of(panel_id)['targets'], control_of(panel_id).error.text()))
    run(panel_id, 'filter')
    yield settled(1.5, over)
    check('targets: and Filter takes off what the row held: nothing stays filtered behind a row that filters nothing',
          not layer(pop).subsetString() and not layer(bat).subsetString(), (status(panel_id), subsets(pop, bat)))
    run(panel_id, 'unfilter')
    yield settled(1.0, over)
    remove(panel_id)
    yield settled(0.5)


def s_reads_the_list():
    """A spatial filter beside the list of its layer, in its panel, starts from what the list chooses and shows no
    selector of its own; what the row chose stays in the project, and is its choice again once the list is gone
    (lot 4 of the 21/12/2026 plan, core/modules/shared_choice.py)."""
    pop, mro, bat = STATE['stores']['GeoPackage']
    model = module('core.modules.model')
    work = os.environ.get('FM_LAYOUT_GUI_WORK', tempfile.gettempdir())
    panel_id = panel('Reads', [('values', pop, dict(field='name'), dict(chosen=['west'])),
                               spatial(pop, [bat], ['east'])])
    yield settled(1.0)
    row = control_of(panel_id, 1)
    check('reads: beside the list of its layer the filter shows no selector, and says whose choice it reads',
          row.reads.isVisible() and row_of(panel_id)['title'] in row.reads.text() and not row._slot.isVisible()
          and row.is_valid(), (row.reads.text(), row._slot.isVisible(), row.error.text()))
    dock().grab().save(os.path.join(work, 'reads_list.png'))
    run(panel_id, 'filter')
    yield settled(1.5, over)
    check('reads: Filter starts from what the list chooses, not from what the row chose',
          names(pop) == {'west'} and names(bat) == touching(['west'], 'pop', 'bat'),
          (status(panel_id), names(pop), names(bat)))
    own = row_of(panel_id, 1)
    check('reads: the row keeps its own choice in the project',
          own['chosen'] == [key_of(pop, 'east')] and own['mode'] == 'multiple_selection', (own['mode'], own['chosen']))
    # Edited in its form, its view is made again and told the source as the list left it (west alone): the feature
    # the row chose by itself is not in it, and stays chosen all the same (review of 22/12/2026)
    controller().save(model.replaced_row(controller().modules(), dict(own, title='Around the zones')))
    yield settled(1.0)
    again, row = row_of(panel_id, 1), control_of(panel_id, 1)
    check('reads: edited after a pass, the row still keeps its own choice, and reads the list',
          again['title'] == 'Around the zones' and again['chosen'] == [key_of(pop, 'east')]
          and row.reads.isVisible() and not row._slot.isVisible(), (again['title'], again['chosen'], row.reads.text()))
    controller().save(model.with_row(controller().modules(), panel_id, dict(row_of(panel_id), chosen=[])))
    yield settled(1.0)
    run(panel_id, 'filter')
    yield settled(1.5, over)
    check('reads: every value unticked, the list shows nothing and the filter has nothing to start from: its '
          'target is given back', names(pop) == set() and not layer(bat).subsetString(),
          (status(panel_id), names(pop), layer(bat).subsetString()))
    # A list has no button to turn it off (model.keyed): it goes when it is removed from the panel.
    controller().save(model.without_row(controller().modules(), row_of(panel_id)['id']))
    yield settled(1.0)
    row = control_of(panel_id)
    check('reads: the list removed from the panel, the filter shows its own selector again',
          [item['kind'] for item in stored(panel_id)['rows']] == ['spatial'] and not row.reads.isVisible()
          and row._slot.isVisible(),
          ([item['kind'] for item in stored(panel_id)['rows']], row.reads.isVisible(), row._slot.isVisible()))
    dock().grab().save(os.path.join(work, 'reads_own.png'))
    run(panel_id, 'filter')
    yield settled(1.5, over)
    check('reads: and Filter starts from what the row chose',
          names(pop) == {'east'} and names(bat) == touching(['east'], 'pop', 'bat'),
          (status(panel_id), names(pop), names(bat)))
    run(panel_id, 'unfilter')
    yield settled(1.0, over)
    check('reads: Unfilter gives the layers back', not layer(pop).subsetString() and not layer(bat).subsetString(),
          subsets(pop, bat))
    remove(panel_id)
    yield settled(0.5)


def s_agent_panel():
    """The panel the agent builds with its tools alone filters once a feature is chosen, and gives the layers back
    (from check_modules_workflow.py, test_agent_builds)."""
    ModuleTools = module('adapters.agent.modules_tools').ModuleTools
    store = module('adapters.modules.store')
    tools = ModuleTools(dock(), type('Protection', (), {'name_of': staticmethod(lambda key: None)})())
    # Without a place the agent makes a panel above FILTERING: with its first list that filters other layers by
    # itself it opens on its own, where it stands (core/modules/roles.py; moved to the bottom until 21/12/2026)
    built = tools.run('create_module', dict(title='Agent panel', layout='rows'))['module']
    check('agent: a panel made without a place stands above FILTERING',
          (built['place'], built.get('duo')) == ('top', 'filtering'), built)
    listed = tools.run('create_widget', dict(kind='spatial', layer='pop_gpkg', targets=['bat_gpkg'], display='name',
                                             predicates=['Intersect'], module=built['id']))
    check('agent: with a list that filters by itself the panel opens on its own, above, and the answer says it',
          (listed['module']['place'], listed['module'].get('duo')) == ('top', None)
          and 'opens on its own' in listed.get('note', ''), (listed['module'], listed.get('note')))
    rows = store.read_modules()
    agent = next(item for item in rows if item['id'] == built['id'])
    model = module('core.modules.model')
    controller().save(model.replaced_row(controller().modules(),
                                         dict(agent['rows'][0], chosen=[key_of('pop_gpkg', 'east')])))
    dock()._fm_sections.open_section(model.section_key(built['id']))
    yield settled(1.0)
    run(built['id'], 'filter')
    yield settled(1.5, over)
    check('agent: the panel it built filters once a feature is chosen',
          names('bat_gpkg') == touching(['east'], 'pop', 'bat'), (names('bat_gpkg'), status(built['id'])))
    run(built['id'], 'unfilter')
    yield settled(1.0, over)
    check('agent: and gives the layers back', not layer('bat_gpkg').subsetString() and not layer('pop_gpkg').subsetString(),
          subsets('pop_gpkg', 'bat_gpkg'))
    remove(built['id'])
    yield settled(1.0)


def s_agent_turn_passes():
    """« Filter directly »: the pass a call of the agent asks waits for the end of its turn, runs in it, and the Undo
    of the turn takes it back with the call (decision of Simon of 24/12/2026). The real passes, on a real dock."""
    mro, bat = 'mro_gpkg', 'bat_gpkg'
    for name in ('pop_gpkg', mro, bat):
        layer(name).setSubsetString('')
    store = module('adapters.modules.store')
    ToolCallPart = module('core.agent.messages').ToolCallPart
    tools = module('adapters.agent.modules_tools').ModuleTools(
        dock(), type('Protection', (), {'name_of': staticmethod(lambda key: None)})())
    was = store.direct() is True
    panel_id = panel('Turn', [('range', bat, dict(field='n'), dict(low=4))])
    yield settled(1.0)
    if not was:
        controller().set_direct(True)
    yield settled(1.5, lambda: over() and bool(layer(bat).subsetString()))
    row_id, filtered, held = row_of(panel_id)['id'], subsets(mro, bat), stored(panel_id)
    check('turn: control, the panel applies by itself', bool(filtered[bat]) and held['applied'], (filtered, held))
    count = dict(kind='stat', layer=mro, module=panel_id)
    turns = (('a widget removed', 'remove_widget', dict(widget_id=row_id)),
             ('a widget changed in its place', 'set_widget', dict(widget_id=row_id, kind='range', layer=mro, field='n')))
    for said, tool, arguments in turns:
        checkpoint = module('adapters.agent.turn_checkpoint').TurnCheckpoint()
        checkpoint.label = said
        refused = ''
        for number, (name, given) in enumerate(((tool, arguments), ('create_widget', count))):
            call = ToolCallPart(f'turn{number}', name, given)
            checkpoint.begin(call)
            try:
                tools.run(name, given)
            except Exception as exc:  # noqa: BLE001 - what the check says
                refused = f'{name}: {exc}'
            checkpoint.end()
            yield later(1.5)  # the model thinks: a pass not held would run now
            check(f'turn, {said}: no pass between two calls ({name})', over() and subsets(mro, bat) == filtered
                  and not refused, (refused, subsets(mro, bat)))
        ended = []
        checkpoint.settle(lambda: ended.append(subsets(mro, bat)))
        check(f'turn, {said}: its end waits for the pass', not ended)
        yield lambda: bool(ended)
        check(f'turn, {said}: over once the pass took the condition back', ended == [{mro: '', bat: ''}] and over(), ended)
        changed_names = checkpoint.commit()
        check(f'turn, {said}: the turn records it', bat in changed_names, changed_names)
        after = stored(panel_id)
        _names, left = checkpoint.undo()
        yield settled(1.5, over)
        now = stored(panel_id)
        check(f'turn, {said}: its Undo gives back the widget, what the panel applied and its filter', not left
              and subsets(mro, bat) == filtered and now['rows'] == held['rows'] and now['applied'] == held['applied']
              and now['applied_settings'] == held['applied_settings'], (left, subsets(mro, bat), now, held))
        _names, left = checkpoint.redo()
        yield settled(1.5, over)
        now = stored(panel_id)
        check(f'turn, {said}: its Redo takes them away again', not left and subsets(mro, bat) == {mro: '', bat: ''}
              and now['rows'] == after['rows'] and now['applied'] == after['applied'], (left, subsets(mro, bat), now))
        # Back to before its second step (the count): the first one stays, and what its pass did
        _names, left = checkpoint.undo_to_step(1)
        yield settled(1.5, over)
        now = stored(panel_id)
        check(f'turn, {said}: back to before the next step, the filter of the widget does not come back alone', not left
              and subsets(mro, bat) == {mro: '', bat: ''} and len(now['rows']) == len(after['rows']) - 1
              and now['applied'] == after['applied'] and now['applied_settings'] == after['applied_settings'],
              (left, subsets(mro, bat), now, after))
        _names, left = checkpoint.undo()
        yield settled(1.5, over)
        now = stored(panel_id)
        check(f'turn, {said}: and forward again', not left and subsets(mro, bat) == {mro: '', bat: ''}
              and now['rows'] == after['rows'] and now['applied'] == after['applied'], (left, subsets(mro, bat), now))
        checkpoint.undo()
        yield settled(1.5, over)
    if not was:
        controller().set_direct(False)
    remove(panel_id)
    yield settled(1.0)
    check('turn: the panel removed leaves no filter', subsets(mro, bat) == {mro: '', bat: ''}, subsets(mro, bat))


def s_agent_protected_layer():
    """A layer protected from the agent, filtered through a panel (27/12/2026): the calls are refused in every mode, the
    pass a call asks all the same writes nothing, and the panel still filters the layer for the user."""
    mro, bat = 'mro_gpkg', 'bat_gpkg'
    for name in ('pop_gpkg', mro, bat):
        layer(name).setSubsetString('')
    store, protected_layers = module('adapters.modules.store'), module('adapters.agent.protected_layers')
    permissions, ToolCallPart = module('core.agent.permissions'), module('core.agent.messages').ToolCallPart
    was = store.direct() is True
    panel_id = panel('Protected', [('range', bat, dict(field='n'), dict(low=4))])
    yield settled(1.0)
    if not was:
        controller().set_direct(True)
    yield settled(1.5, lambda: over() and bool(layer(bat).subsetString()))
    row_id, filtered, held = row_of(panel_id)['id'], subsets(mro, bat), stored(panel_id)
    check('protected: control, the panel applies by itself', bool(filtered[bat]) and held['applied'], (filtered, held))
    protected_layers.write_ids([layer(bat).id()], project)

    executor = module('core.agent.tool_executor').ToolExecutor(module('core.agent.tool_catalog').chat_tools(), {})
    policy = permissions.PermissionPolicy(permissions.AUTONOMOUS, protector=protected_layers.ProjectProtection())

    def refused(name, arguments):
        """In Auto, that asks nothing: the verdict of the call, and the layer its refusal names."""
        call = ToolCallPart('protected', name, arguments)
        return (executor.verdict(call, policy) == permissions.PROTECTED
                and bat in executor.refused(call, policy).content)
    other = dict(widget_id=row_id, kind='range', layer=mro, field='n')
    for said, name, arguments in (
            ('its widget changed for another layer', 'set_widget', other),
            ('its widget removed', 'remove_widget', dict(widget_id=row_id)),
            ('its panel removed', 'remove_module', dict(module_id=panel_id)),
            ('a spatial filter that targets it', 'create_widget',
             dict(kind='spatial', layer=mro, targets=[bat], display='name', module=panel_id)),
            ('a spatial filter that filters it as its source', 'create_widget',
             dict(kind='spatial', layer=bat, targets=[mro], display='n', module=panel_id,
                  options=dict(mode='custom_selection', expression='"n" > 4', filter_source=True))),
            ('its filter cleared', 'clear_filters', dict(layers=[bat]))):
        check(f'protected: refused in Auto, {said}', refused(name, arguments), (name, arguments))
    check('protected: not refused, a title and a widget that filters nothing',
          not refused('set_module', dict(module_id=panel_id, title='Renamed'))
          and not refused('create_widget', dict(kind='stat', layer=bat, module=panel_id)))

    # Its source opened a second time, its filter in the address of the first
    twin = QgsVectorLayer(layer(bat).source(), 'twin', layer(bat).providerType())
    project.addMapLayer(twin)
    yield settled(1.0)
    edits = dict(values=dict(n=1), expression='"n" = 4')
    check('protected: refused in Auto, its data edited through another layer on the same source',
          twin.isValid() and refused('update_features', dict(edits, layer='twin')), twin.source())
    check('protected: not refused, that layer filtered, nor the data of another table edited',
          not refused('apply_filter', dict(layer_name='twin', expression='"n" > 4'))
          and not refused('update_features', dict(edits, layer=mro)))
    project.removeMapLayer(twin.id())
    yield settled(1.0)

    # A call that would get past the refusal (a tool that does not say what it changes): its pass writes nothing
    tools = module('adapters.agent.modules_tools').ModuleTools(
        dock(), type('Protection', (), {'name_of': staticmethod(lambda key: None)})())
    checkpoint = module('adapters.agent.turn_checkpoint').TurnCheckpoint()
    checkpoint.label = 'protected'
    checkpoint.begin(ToolCallPart('protected', 'set_widget', other))
    tools.run('set_widget', other)
    checkpoint.end()
    ended = []
    checkpoint.settle(lambda: ended.append(subsets(mro, bat)))
    yield lambda: bool(ended)
    yield settled(1.0, over)
    check('protected: the pass of the agent leaves its filter', subsets(mro, bat) == filtered
          and stored(panel_id)['applied'] == held['applied'], (subsets(mro, bat), filtered, stored(panel_id)))
    check('protected: and the panel says why', bat in status(panel_id) and 'protected' in status(panel_id)
          if QgsApplication.locale().startswith('en') else bat in status(panel_id), status(panel_id))
    checkpoint.commit()
    _names, left = checkpoint.undo()
    yield settled(1.5, over)
    check('protected: Undo gives the widget back, its filter where it was', not left
          and row_of(panel_id)['layer_id'] == layer(bat).id() and subsets(mro, bat) == filtered,
          (left, row_of(panel_id), subsets(mro, bat)))

    # The user, on the same panel, the layer still protected: a choice that applies by itself, Unfilter, Filter
    controller()._row_changed(controller()._generation, controller().tab(panel_id), dict(row_of(panel_id), low=5))
    yield settled(1.5, lambda: over() and subsets(bat) != {bat: filtered[bat]})
    chosen = layer(bat).subsetString()
    check('protected: a choice of the user filters it at once', '5' in chosen and chosen != filtered[bat], chosen)
    run(panel_id, 'unfilter')
    yield settled(1.5, over)
    check('protected: Unfilter of the user takes its filter off', not layer(bat).subsetString(), layer(bat).subsetString())
    run(panel_id, 'filter')
    yield settled(1.5, over)
    check('protected: Filter of the user filters it', layer(bat).subsetString() == chosen, layer(bat).subsetString())
    protected_layers.write_ids([], project)
    check('protected: free again, the agent may change its widget', not refused('set_widget', other))
    if not was:
        controller().set_direct(False)
    remove(panel_id)
    yield settled(1.0)
    check('protected: the panel removed by the user leaves no filter', subsets(mro, bat) == {mro: '', bat: ''},
          subsets(mro, bat))


def s_agent_panel_order():
    """The Undo and the Redo of a turn give the tabs back in their order (follow-ups of #227); a panel says that the
    agent took its filter off its layer."""
    bat = 'bat_gpkg'
    layer(bat).setSubsetString('')
    ToolCallPart = module('core.agent.messages').ToolCallPart
    TurnCheckpoint = module('adapters.agent.turn_checkpoint').TurnCheckpoint
    tools = module('adapters.agent.modules_tools').ModuleTools(
        dock(), type('Protection', (), {'name_of': staticmethod(lambda key: None)})())
    was = module('adapters.modules.store').direct() is True
    if was:
        controller().set_direct(False)
    first, second, third = (panel(f'Order {number}', [('range', bat, dict(field='n'), {})]) for number in range(3))
    yield settled(1.0)
    key = module('core.modules.model').section_key

    def order():
        """(in the project, in the tabs of the dock) of the three panels, those there."""
        rail = list(dock()._fm_sections.bottom_rail.sections())
        ours = (first, second, third)
        return ([item['id'] for item in controller().modules() if item['id'] in ours],
                sorted((name for name in ours if key(name) in rail), key=lambda name: rail.index(key(name))))
    start = order()
    check('order: control, three panels in the order they were made', start == ([first, second, third],) * 2, start)
    turns = (('one removed, the next one renamed', (('remove_module', dict(module_id=first)),
                                                    ('set_module', dict(module_id=second, title='Renamed'))),
              [second, third]),
             ('one only moved', (('set_module', dict(module_id=third, position=[
                 item['id'] for item in controller().modules()].index(first))),), [third, first, second]))
    for said, calls, wanted in turns:
        checkpoint = TurnCheckpoint()
        checkpoint.label = said
        for number, (name, given) in enumerate(calls):
            checkpoint.begin(ToolCallPart(f'order{number}', name, given))
            tools.run(name, given)
            checkpoint.end()
        checkpoint.commit()
        yield settled(1.0, over)
        check(f'order, {said}: control, as the turn left them', order() == (wanted,) * 2, order())
        _names, left = checkpoint.undo()
        yield settled(1.0, over)
        check(f'order, {said}: its Undo gives them back in their order', order() == start and not left, (order(), left))
        _names, left = checkpoint.redo()
        yield settled(1.0, over)
        check(f'order, {said}: its Redo too', order() == (wanted,) * 2 and not left, (order(), left))
        checkpoint.undo()
        yield settled(1.0, over)
    for name in (second, third):
        remove(name)
    controller().save(module('core.modules.model').with_row(
        controller().modules(), first, dict(row_of(first), low=4)))
    run(first, 'filter')
    yield settled(1.5, over)
    controller().refresh_status()
    check('order: control, the panel filters its layer', bool(layer(bat).subsetString())
          and runner().carried(stored(first)) == {layer(bat).id()}, (layer(bat).subsetString(), status(first)))
    module('adapters.public_api.operations').clear_filters([layer(bat)])  # clear_filters of the agent
    yield settled(1.0, over)
    controller().refresh_status()
    no_longer = module('ui.controllers.modules_controller')._tr('The layers no longer carry this filter')
    check('a layer the agent unfilters: its panel says so, and no band names it any more', status(first) == no_longer
          and not runner().carried(stored(first)) and not runner().standing(stored(first)), status(first))
    remove(first)
    if was:
        controller().set_direct(True)
    yield settled(1.0)


def s_agent_widget_order():
    """A widget the agent moves (``set_widget``, ``options.position``) moves on the real dock, in the panel the project
    keeps and in what the agent reads next; the Undo and the Redo of the turn follow; one the user moved since stays."""
    bat = 'bat_gpkg'
    layer(bat).setSubsetString('')
    ToolCallPart = module('core.agent.messages').ToolCallPart
    TurnCheckpoint = module('adapters.agent.turn_checkpoint').TurnCheckpoint
    modules_tools = module('adapters.agent.modules_tools')
    tools = modules_tools.ModuleTools(dock(), type('Protection', (), {'name_of': staticmethod(lambda key: None)})())
    for layout in ('rows', 'groups'):
        name = panel(f'Moves in {layout}', [('stat', bat, {}, {}), ('range', bat, dict(field='n'), {}),
                                            ('stat', 'mro_gpkg', {}, {})])
        tools.run('set_module', dict(module_id=name, layout=layout))
        yield settled(1.0, over)
        count, span, other = (row['id'] for row in stored(name)['rows'])

        def order():
            """(on the screen from the top, in the project, as the agent reads them)"""
            tab = controller().tab(name)
            tops = {row_id: tab.control(row_id).mapTo(tab, QPoint(0, 0)).y() for row_id in (count, span, other)}
            read = next(item for item in modules_tools.as_read(dock(), controller().modules()) if item['id'] == name)
            seen = (sorted(tops, key=tops.get) if tab.isVisible() and len(set(tops.values())) == 3
                    else ('not laid out', tab.isVisible(), tops))
            return (seen,
                    [row['id'] for row in stored(name)['rows']], [row['id'] for row in read['rows']])

        def shown():
            dock()._fm_sections.open_section(module('core.modules.model').section_key(name))
            return settled(1.0, over)
        start, moved = [count, span, other], [other, count, span]
        yield shown()
        check(f'widget order, {layout}: control, as they were made', order() == (start,) * 3, order())
        checkpoint = TurnCheckpoint()
        checkpoint.label = 'moved'
        checkpoint.begin(ToolCallPart('move0', 'set_widget', dict(widget_id=other, options=dict(position=0))))
        answer = tools.run('set_widget', dict(widget_id=other, options=dict(position=0)))
        checkpoint.end()
        checkpoint.commit()
        yield shown()
        check(f'widget order, {layout}: the widget moved by the agent moves on the screen too', order() == (moved,) * 3,
              (order(), answer.get('note')))
        _names, left = checkpoint.undo()
        yield shown()
        check(f'widget order, {layout}: the Undo of the turn puts it back', order() == (start,) * 3 and not left,
              (order(), left))
        _names, left = checkpoint.redo()
        yield shown()
        check(f'widget order, {layout}: its Redo moves it again', order() == (moved,) * 3 and not left, (order(), left))
        placed = dock()._fm_layout_editor.place_row(span, 0) if hasattr(dock(), '_fm_layout_editor') else None
        if placed:  # as Move up of a session leaves it: on the screen
            yield shown()
            seen = order()[0]
            checkpoint.undo()
            yield shown()
            check(f'widget order, {layout}: moved by the user since, it stays where they put it',
                  seen[0] == span and order()[0] == seen, (seen, order()))
        else:
            print(f'SKIP  widget order, {layout}: no session editor to move a widget by hand', flush=True)
        remove(name)
        yield settled(1.0, over)


def s_session_widget_order():
    """« Move down » of a layout session on a spatial filter, then Done: the rows of the project follow what is shown,
    the panel has something else to apply, and one that filters by itself runs its pass again (limit lifted on
    28/12/2026); a session discarded changes nothing."""
    bat = 'bat_gpkg'
    layer(bat).setSubsetString('')
    was = module('adapters.modules.store').direct() is True
    if was:
        controller().set_direct(False)
    modules_tools = module('adapters.agent.modules_tools')
    key_of_module = module('core.modules.model').section_key
    name = panel('Session order', [('stat', bat, {}, {}), spatial('pop_gpkg', [bat], ('west',)),
                                   spatial('mro_gpkg', [bat], ('mro_w1',))])
    yield settled(1.0, over)
    run(name, 'filter')
    yield settled(1.5, over)
    count, first, second = (row['id'] for row in stored(name)['rows'])
    editor = dock()._fm_layout_editor

    def order():
        """(on the screen from the top, in the project, as the agent reads them)"""
        tab = controller().tab(name)
        tops = {row_id: tab.control(row_id).mapTo(tab, QPoint(0, 0)).y() for row_id in (count, first, second)}
        read = next(item for item in modules_tools.as_read(dock(), controller().modules()) if item['id'] == name)
        return (sorted(tops, key=tops.get), [row['id'] for row in stored(name)['rows']],
                [row['id'] for row in read['rows']])

    def said():
        controller().refresh_status()
        return status(name)
    pending = module('ui.controllers.modules_controller')._tr('Changes to apply · click Filter')
    start, moved = [count, first, second], [count, second, first]
    dock()._fm_sections.open_section(key_of_module(name))
    yield settled(1.0, over)
    check('session order: control, applied as they were made',
          order() == (start,) * 3 and said() != pending, (order(), said()))
    check('session order: the session opens', editor.begin_panel(key_of_module(name)))
    yield settled(1.0, over)
    check('session order: Move down', editor._step_row(first, 1))
    editor.abandon()
    yield settled(1.0, over)
    check('session order: discarded, nothing moved', order() == (start,) * 3 and said() != pending, (order(), said()))
    editor.begin_panel(key_of_module(name))
    yield settled(1.0, over)
    editor._step_row(first, 1)
    editor.finish()
    yield settled(1.5, over)
    check('session order: Done, the project keeps the order shown', order() == (moved,) * 3, order())
    check('session order: two spatial filters swapped, the panel says it has something to apply', said() == pending,
          said())
    run(name, 'filter')
    yield settled(1.5, over)
    controller().set_direct(True)
    yield settled(1.5, over)
    editor.begin_panel(key_of_module(name))
    yield settled(1.0, over)
    editor._step_row(second, 1)
    editor.finish()
    yield settled(2.0, over)
    fingerprint = module('core.modules.apply_plan').settings
    check('session order: a panel that filters by itself runs its pass again', order() == (start,) * 3
          and stored(name).get('applied_settings') == fingerprint(stored(name)) and said() != pending,
          (order(), said()))
    remove(name)
    controller().set_direct(was)
    layer(bat).setSubsetString('')
    yield settled(1.0, over)


def s_agent_dashboard_page():
    """``dashboard`` of set_module on the real dock and its panels window: a panel sent to the page, its tiles and the map
    where they are asked, on the screen and in the answer; the Undo and the Redo of the turn; the page kept under a name in
    the project; the tab of the relations, shown and read; a panel the user moved since stays. ``margin``: a button of the
    margin of a panel hidden on the screen, and given back by Undo."""
    bat = 'bat_gpkg'
    layer(bat).setSubsetString('')
    grid, page_state = module('core.modules.window_grid'), module('core.modules.page_state')
    pages_store = module('adapters.modules.pages_store')
    ToolCallPart = module('core.agent.messages').ToolCallPart
    TurnCheckpoint = module('adapters.agent.turn_checkpoint').TurnCheckpoint
    tools = module('adapters.agent.modules_tools').ModuleTools(
        dock(), type('Protection', (), {'name_of': staticmethod(lambda key: None)})())
    panels, key_of_panel = dock()._fm_panels, module('core.modules.model').section_key
    first = panel('On the page', [('stat', bat, {}, {}), ('range', bat, dict(field='n'), {})])
    second = panel('Beside', [('stat', 'mro_gpkg', {}, {})])
    yield settled(1.0, over)
    count, span = (row['id'] for row in stored(first)['rows'])
    work = os.environ.get('FM_LAYOUT_GUI_WORK', tempfile.gettempdir())

    def turn(*calls):
        checkpoint, answers = TurnCheckpoint(), []
        checkpoint.label = 'page'
        for number, (name, given) in enumerate(calls):
            checkpoint.begin(ToolCallPart(f'page{number}', name, given))
            answers.append(tools.run(name, given))
            checkpoint.end()
        checkpoint.commit()
        return checkpoint, answers

    def on_screen(*names):
        """The tiles of the page where the window draws them, in the cells they stand on."""
        window = panels._panels_window
        board = getattr(window, 'board', None)
        if board is None or not window.isVisible() or not board.active:
            return None
        found = {}
        for name in names:
            tile = window.window_map if name == grid.MAP else board.tile(name)
            if tile is None or not tile.isVisible():
                return None
            place, edge = tile.geometry(), module('ui.layout.panels_board').PAGE_MARGIN
            found[name] = next((cell for cell in board.shown_cells.values() if grid.rect_of(
                cell, board.page_width(), board.shown_columns)[:2] == (place.x() - edge, place.y() - edge)), None)
        return found
    # The project as one nobody arranged: it follows the profile, and the turn gives it a layout of its own
    editor = dock()._fm_layout_editor
    module('adapters.modules.layout_store').remove(project)
    editor._state, editor._version = editor.capture(), 0

    def own_layout():
        return project.readEntry('FilterMate', 'ui_layout', '')[0] != ''
    before = panels.places()
    asked = {span: dict(column=6, row=0, wide=6, high=12), 'map': dict(column=0, row=30, wide=12, high=18)}
    checkpoint, answers = turn(('set_module', dict(module_id=first, dashboard=dict(on=True, map=True, tiles=asked))))
    yield settled(2.0, over)
    said, after = answers[0].get('dashboard') or {}, panels.places()
    cells = panels.page_cells() or {}
    check('page: the panel is on the page, its widgets there, no more in the dock', panels.windowed() == (key_of_panel(first),)
          and panels._panels_window.isAncestorOf(controller().tab(first).control(span)), panels.places())
    check('page: the answer says the tiles as the page has them', said.get('tiles') == {
        page_state.told_tile(name): list(cells[name]) for name in grid.reading(cells)} and said.get('map') is True, said)
    check('page: the tile asked stands where it was asked, on the screen too',
          tuple(cells.get(span, ())) == (6, 0, 6, 12) and (on_screen(span) or {}).get(span) == (6, 0, 6, 12),
          (cells, on_screen(span), answers[0].get('note')))
    check('page: the map is among the tiles, and said higher than it was asked: the page leaves no room above it',
          cells.get(grid.MAP) == (0, 12, 12, 18) and on_screen(grid.MAP) is not None
          and 'not as asked: map (row 30 asked, 12)' in (answers[0].get('note') or ''),
          (cells.get(grid.MAP), answers[0].get('note')))
    figure, driver, waited = controller().tab(first).control(count).value, controller()._driver, later(20)
    yield lambda: figure.text().startswith('7') or waited()
    check('page: the figures of the panel are read there', figure.text().startswith('7'),
          (figure.text(), driver._waiting, driver._stat_timer.isActive(), driver._stat_timer.interval(),
           controller().tab(first).in_view()))
    if panels._panels_window is not None:
        panels._panels_window.grab().save(os.path.join(work, 'dashboard_page.png'))
    given = own_layout()
    done, left = checkpoint.undo()
    yield settled(1.5, over)
    check('page: the Undo of the turn puts the panel back in the dock, the page as it was', panels.places() == before
          and not panels._panels_window.isVisible() and dock().isAncestorOf(controller().tab(first)) and not left,
          (panels.places(), before, done, left))
    check('page: the layout the turn gave to a project that had none goes with it', given and not own_layout()
          and editor._version == 0, (given, own_layout(), editor._version))
    _done, left = checkpoint.redo()
    yield settled(2.0, over)
    check('page: its Redo sends it again, its tiles and the map where they were', panels.places() == after
          and panels.page_cells() == cells and on_screen(span) == {span: (6, 0, 6, 12)} and not left,
          (panels.places(), after, left))
    turn(('set_module', dict(module_id=first, dashboard=dict(save='Meeting'))))
    path = os.path.join(tempfile.mkdtemp(prefix='fm_page_'), 'page.qgz')
    was = project.fileName()
    written, other = project.write(path), QgsProject()
    project.setFileName(was)
    check('page: kept under a name, it is in the project file with the layout of the panels', written and other.read(path)
          and pages_store.read_pages(other).get('Meeting', {}).get('page') == [key_of_panel(first)]
          and grid.read(pages_store.read_pages(other)['Meeting']['grid']).get(span) == (6, 0, 6, 12)
          and 'panels' in json.loads(other.readEntry('FilterMate', 'ui_layout', '{}')[0]), pages_store.read_pages(other))
    checkpoint, answers = turn(('set_module', dict(module_id=first, dashboard=dict(on=False))),
                               ('set_module', dict(module_id=second, dashboard=dict(on=True, map=False))),
                               ('set_module', dict(module_id=second, dashboard=dict(use='Meeting'))))
    yield settled(2.0, over)
    check('page: shown again by its name, it takes the place of the other', panels.windowed() == (key_of_panel(first),)
          and panels.page_cells() == cells and 'note' not in answers[-1], (panels.places(), answers[-1].get('note')))
    checkpoint, answers = turn(('set_module', dict(module_id=second, dashboard=dict(forget='Meeting'))))
    forgotten, (_done, left) = pages_store.read_pages(), checkpoint.undo()
    yield settled(0.5, over)
    check('page: forgotten, its name goes, and the Undo of the turn gives it back', forgotten == {} and not left
          and list(pages_store.read_pages()) == ['Meeting'] and panels.page_cells() == cells, (forgotten, left))
    checkpoint, answers = turn(('set_module', dict(module_id=first, dashboard=dict(show='relations'))))
    yield settled(1.5, over)
    window, said = panels._panels_window, answers[0].get('dashboard') or {}
    check('relations: the agent shows their tab, and reads what it draws', window.tab() == 'relations'
          and window.relations.isVisible() and said.get('show') == 'relations'
          and isinstance((said.get('relations') or {}).get('links'), list) and 'note' not in answers[0], answers[0])
    window.grab().save(os.path.join(work, 'dashboard_relations.png'))
    _done, left = checkpoint.undo()
    yield settled(1.0, over)
    check('relations: the Undo of the turn shows the page again, as it was', window.tab() == 'dashboard' and not left
          and panels.page_cells() == cells and on_screen(span) == {span: (6, 0, 6, 12)}, (window.tab(), left))
    checkpoint, _answers = turn(('set_module', dict(module_id=second, dashboard=dict(on=True))))
    yield settled(1.5, over)
    panels.detach(key_of_panel(second))  # as the user, from the menu of its head
    yield settled(1.0, over)
    _done, left = checkpoint.undo()
    yield settled(1.0, over)
    check('page: a panel the user took apart since stays there, and is named', left == ['Beside']
          and panels.panel(key_of_panel(second)) is not None, (left, panels.places()))
    tools.run('set_module', dict(module_id=first, dashboard=dict(on=False)))
    panels.attach(key_of_panel(second))
    yield settled(1.0, over)
    checkpoint, answers = turn(('set_module', dict(module_id=first, margin=dict(zoom=False))))
    check('margin: a panel below, alone, shows none: the choice is kept, and the agent is told', stored(first).get(
        'margin') == {'zoom': False} and 'no margin' in (answers[0].get('note') or ''), answers[0])
    checkpoint.undo()
    tools.run('set_module', dict(module_id=first, place='top'))
    dock()._fm_sections.open_section(key_of_panel(first))
    yield settled(1.5, over)

    def in_margin():
        """The buttons beside the panel, as the screen shows them."""
        return [name for name, button in controller().tab(first).actions.buttons.items() if button.isVisible()]
    was = in_margin()
    checkpoint, answers = turn(('set_module', dict(module_id=first, margin=dict(zoom=False))))
    yield settled(1.0, over)
    check('margin: the button the agent hides leaves the screen, the others stay', 'zoom' in was and len(was) > 1
          and in_margin() == [name for name in was if name != 'zoom'] and answers[0].get('margin')
          and 'zoom' not in answers[0]['margin'] and 'note' not in answers[0], (was, in_margin(), answers[0]))
    dock().grab().save(os.path.join(work, 'margin_without_zoom.png'))
    _done, left = checkpoint.undo()
    yield settled(1.0, over)
    dock()._fm_sections.open_section(key_of_panel(first))  # the panels are read again: the one open is folded
    yield settled(1.0, over)
    check('margin: the Undo of the turn shows it again', in_margin() == was and not left
          and not stored(first).get('margin'), (was, in_margin(), left, controller().tab(first).isVisible()))
    pages_store.write_pages({})
    for name in (first, second):
        remove(name)
    yield settled(1.0, over)


def s_agent_panel_meanwhile():
    """What the user does to the panels while a turn of the agent runs stays when the turn is undone, taken back to
    before a step, or done again: a panel made and filtered by hand, a widget merged into another panel."""
    bat = 'bat_gpkg'
    layer(bat).setSubsetString('')
    model, store = module('core.modules.model'), module('adapters.modules.store')
    ToolCallPart = module('core.agent.messages').ToolCallPart
    TurnCheckpoint = module('adapters.agent.turn_checkpoint').TurnCheckpoint
    tools = module('adapters.agent.modules_tools').ModuleTools(
        dock(), type('Protection', (), {'name_of': staticmethod(lambda key: None)})())
    was = store.direct() is True
    if was:
        controller().set_direct(False)
    wide = [('range', bat, dict(field='n'), {}), ('values', bat, dict(field='name'), dict(title='Second'))]
    first, second = panel('Meanwhile 1', wide), panel('Meanwhile 2', [('range', bat, dict(field='n'), {})])
    yield settled(1.0)

    def shown():
        """{title: the titles of its widgets} of the panels, each with its tab."""
        sections = dock()._fm_sections
        rail = [*sections.bottom_rail.sections(), *sections.top_rail.sections()]
        return {tab['title']: [row['title'] for row in tab['rows']] for tab in controller().modules()
                if model.section_key(tab['id']) in rail}
    start = shown()
    made = []

    def turn(*items):
        """(tool, its arguments, what the user does while it runs)."""
        checkpoint = TurnCheckpoint()
        checkpoint.label = 'meanwhile'
        for number, (name, given, gesture) in enumerate(items):
            checkpoint.begin(ToolCallPart(f'meanwhile{number}', name, given))
            if name != 'zoom_to':
                tools.run(name, given)
            if gesture is not None:
                gesture()
            checkpoint.end()
        checkpoint.commit()
        return checkpoint

    def mine():
        made.append(panel('Mine', [('range', bat, dict(field='n'), dict(low=4))]))
    checkpoint = turn(('set_module', dict(module_id=first, title='Renamed'), None), ('zoom_to', {}, mine),
                      ('set_module', dict(module_id=second, title='Renamed too'), None))
    yield settled(1.0, over)
    run(made[0], 'filter')
    yield settled(1.5, over)
    filtered, end = layer(bat).subsetString(), shown()
    check('meanwhile: control, a panel made during the turn filters its layer', bool(filtered) and set(end) == (
        set(start) - {'Meanwhile 1', 'Meanwhile 2'}) | {'Renamed', 'Renamed too', 'Mine'}, (filtered, end))
    for said, back, again in (('its Undo', checkpoint.undo, checkpoint.redo),
                              ('back to before its first step', lambda: checkpoint.undo_to_step(0), checkpoint.undo)):
        _names, left = back()
        yield settled(1.0, over)
        check(f'meanwhile, {said}: the panel of the user stays, with its widget and its filter', shown() == dict(
            start, Mine=end['Mine']) and layer(bat).subsetString() == filtered and not left, (shown(), left))
        _names, left = again()
        yield settled(1.0, over)
        check(f'meanwhile, {said} taken back: as the turn left them', shown() == end and not left, (shown(), left))
    checkpoint.undo()
    remove(made[0])
    yield settled(1.0, over)

    def merges():
        """The user puts the widget the agent split off in the second panel."""
        taken = next(tab for tab in controller().modules() if tab['title'] == 'Split off')
        controller().save(model.without_module(model.moved_row(
            controller().modules(), taken['rows'][0]['id'], second, 0), taken['id']))
    split = dict(module_id=first, parts=[dict(title='Split off', widgets=[row_of(first, 1)['id']])])
    checkpoint = turn(('split_module', split, None), ('zoom_to', {}, None))
    merges()
    yield settled(1.0, over)
    end = shown()
    check('meanwhile: control, the widget split off is in the second panel', len(end['Meanwhile 1']) == 1
          and 'Second' in end['Meanwhile 2'], end)
    for said, back in (('Undo', checkpoint.undo), ('Redo', checkpoint.redo)):
        _names, left = back()
        yield settled(1.0, over)
        check(f'meanwhile, {said} of a split: the widget is where the user put it, there only', shown() == end,
              (shown(), left))
    for name in (first, second):
        remove(name)
    if was:
        controller().set_direct(True)
    yield settled(1.0)


def s_runner_checks():
    """What the runner checks of check_modules_workflow.py (test_runner) became with the pass."""
    pop, mro, bat = 'pop_gpkg', 'mro_gpkg', 'bat_gpkg'
    model, store = module('core.modules.model'), module('adapters.modules.store')
    for name in (pop, mro, bat):
        layer(name).setSubsetString('')
    panel_id = panel('Runner', [spatial(pop, [bat], ['west']), ('range', bat, dict(field='n'), dict(low=4))])
    yield settled(1.0)
    run(panel_id, 'filter')
    yield settled(1.5, over)
    both = touching(['west'], 'pop', 'bat') & {name for number, name in enumerate(BAT, 1) if number >= 4}
    check('runner: a spatial filter and a range filter together', names(bat) == both, (names(bat), status(panel_id)))
    check('runner: the source keeps the chosen feature', names(pop) == {'west'}
          and layer(pop).id() in stored(panel_id)['applied'])
    check('runner: one click is one step of Undo', undo_steps(panel_id) == 1, undo_steps(panel_id))
    check('runner: the filter is reported as applied', runner().state_of(stored(panel_id)) == 'applied')
    spatial_id = row_of(panel_id)['id']
    controller().save(model.without_row(controller().modules(), spatial_id))
    check('runner: what the spatial filter holds survives removing its row',
          stored(panel_id)['applied'][layer(bat).id()].get('spatial') is True)
    run(panel_id, 'unfilter')
    yield settled(1.0, over)
    check('runner: Unfilter releases a spatial filter removed since it applied', not layer(bat).subsetString()
          and not layer(pop).subsetString(), subsets(pop, bat))
    remove(panel_id)
    yield settled(1.0)
    panel_id = panel('Runner 2', [spatial(pop, [bat], ['west']), spatial(mro, [bat], ['mro_w1'])])
    yield settled(1.0)
    # A canceled pass changes nothing.
    run(panel_id, 'filter')
    controller().cancel()
    yield settled(1.5, over)
    check('runner: a canceled pass changes nothing', all(not text for text in subsets(pop, mro, bat).values())
          and not stored(panel_id)['applied'], (subsets(pop, mro, bat), status(panel_id)))
    # A target in edit mode refuses the whole panel.
    layer(bat).startEditing()
    run(panel_id, 'filter')
    yield settled(1.0, over)
    check('runner: editing blocks the whole panel', not stored(panel_id)['applied'] and 'edits' in status(panel_id)
          and not layer(pop).subsetString(), status(panel_id))
    layer(bat).rollBack()
    # A row turned off has no effect; all off releases what the panel holds.
    run(panel_id, 'filter')
    yield settled(1.5, over)
    rows = stored(panel_id)['rows']
    controller().save(model.replaced_row(controller().modules(), dict(rows[1], on=False)))
    run(panel_id, 'filter')
    yield settled(1.5, over)
    check('runner: a spatial filter turned off has no effect', names(bat) == touching(['west'], 'pop', 'bat')
          and not layer(mro).subsetString(), (names(bat), layer(mro).subsetString()))
    controller().save(model.replaced_row(controller().modules(), dict(stored(panel_id)['rows'][0], on=False)))
    run(panel_id, 'filter')
    yield settled(1.5, over)
    check('runner: every row turned off releases what the panel holds',
          all(not text for text in subsets(pop, mro, bat).values()), subsets(pop, mro, bat))
    remove(panel_id)
    yield settled(1.0)
    # A missing source is named and left out; the panel offers no Filtrer with it.
    gone = panel('Runner 3', [spatial(mro, [bat], ['mro_w1'])])
    modules = controller().modules()
    row = dict(stored(gone)['rows'][0], layer_id='gone', layer_name='Gone')
    controller().save(model.replaced_row(modules, row))
    yield settled(1.0)
    reports = []
    module('adapters.modules.panel_pass').PanelPass(
        stored(gone), project=project, launch=controller()._launch, environment=controller()._environment,
        on_done=reports.append).start()
    check('runner: a missing source is named and left out', len(reports) == 1 and 'Gone' in reports[0].skipped
          and not reports[0].done and not layer(bat).subsetString(), reports)
    check('runner: and the panel cannot filter with it', not controller().tab(gone).is_valid())
    remove(gone)
    yield settled(1.0)
    # The agent cannot take away the filter of a protected target; it can once the target is free.
    panel_id = panel('Runner 4', [spatial(pop, [bat], ['west'])])
    yield settled(1.0)
    run(panel_id, 'filter')
    yield settled(1.5, over)
    ToolFailure = module('core.agent.tool_executor').ToolFailure
    protection = type('Protection', (), {})()
    protection.name_of = lambda key: bat if key == layer(bat).id() else None
    tools = module('adapters.agent.modules_tools').ModuleTools(dock(), protection)
    try:
        tools.run('remove_module', dict(module_id=panel_id))
    except ToolFailure:
        check('runner: the agent cannot remove a protected target\'s filter', bool(layer(bat).subsetString())
              and stored(panel_id) is not None)
    else:
        check('runner: the agent cannot remove a protected target\'s filter', False)
    protection.name_of = lambda key: None
    tools.run('remove_module', dict(module_id=panel_id))
    check('runner: the agent\'s removal releases the filter', not layer(bat).subsetString()
          and stored(panel_id) is None and all(item['id'] != panel_id for item in store.read_modules()))
    yield settled(1.0)


def s_project_changed_during_pass():
    """The project changed while a pass runs: the pass stops, the next project keeps its own filter (Review Focus 4)."""
    pop, bat = 'pop_gpkg', 'bat_gpkg'
    panel_id = panel('Switch', [spatial(pop, [bat], ['west'])])
    yield settled(1.0)
    bat_id = layer(bat).id()
    layer(bat).setSubsetString('"n" = 2')
    path = os.path.join(tempfile.mkdtemp(prefix='fm_switch_'), 'next.qgz')
    project.write(path)
    layer(bat).setSubsetString('')
    run(panel_id, 'filter')
    project.clear()
    opened = project.read(path)
    yield settled(2.0, lambda: layer(bat) is not None and layer(bat).id() in app().PROJECT_LAYERS)
    replacement = project.mapLayer(bat_id)
    check('runner: a project changed during a pass keeps its own filter, the pass ends',
          opened and replacement is not None and replacement.subsetString() == '"n" = 2' and over(),
          (opened, replacement and replacement.subsetString(), over()))
    remove(panel_id)
    for name in ('pop_gpkg', 'mro_gpkg', 'bat_gpkg'):
        layer(name).setSubsetString('')
    yield settled(1.0)


def s_filtering_changed_during_task():
    """The baseline of the step above: the project changed while FILTERING's own Filter runs (no panel)."""
    pop, bat = 'pop_gpkg', 'bat_gpkg'
    yield from dock_choose(pop, WEST_ONLY, [bat], BUFFER)
    bat_id = layer(bat).id()
    layer(bat).setSubsetString('"n" = 2')
    path = os.path.join(tempfile.mkdtemp(prefix='fm_switch_'), 'next.qgz')
    project.write(path)
    layer(bat).setSubsetString('')
    dock().launchTaskEvent(False, 'filter')
    # FILTERING's launch may go through the event loop: the project is cleared once its task runs, as for a pass
    yield lambda: not tasks_idle() or bool(layer(bat).subsetString())
    info(f'FILTERING: the project cleared while its task runs: {not tasks_idle()}')
    project.clear()
    opened = project.read(path)
    yield settled(2.0, lambda: layer(bat) is not None and layer(bat).id() in app().PROJECT_LAYERS)
    replacement = project.mapLayer(bat_id)
    check('FILTERING: a project changed during its filter keeps its own filter',
          opened and replacement is not None and replacement.subsetString() == '"n" = 2',
          (opened, replacement and replacement.subsetString()))


def engine_runs():
    """A worker of FilterMate is inside the run() of a filter (tasks_idle also waits for its end to be told)."""
    service = module('core.services.task_management_service')
    return any(service._run_lock(task).locked() for task in service._unfinished_layer_tasks())


def in_a_run(delay, action):
    """Call ``action`` ``delay`` seconds after the next filter enters run(); ``done`` then holds what it returns, and
    ``lasts`` how long run() took. The worker tells it itself: a short run() is over between two looks from here."""
    engine = module('core.tasks.filter_task').FilterEngineTask
    genuine = engine.run
    state = {'since': None, 'lasts': None, 'done': None}

    def timed(task):
        engine.run = genuine
        state['since'] = time.time()
        try:
            return genuine(task)
        finally:
            state['lasts'] = time.time() - state['since']

    def look():  # every millisecond: the conditions of the steps are every 250 ms, longer than the whole task
        if state['since'] is not None and time.time() - state['since'] >= delay:
            state['done'] = [action()]
        else:
            QTimer.singleShot(1, look)

    engine.run = timed
    look()
    return state


def s_project_cleared_at_every_moment():
    """#833: the project cleared at moments spread over the task of a pass. QGIS 4.5 died in the engine's worker, which
    called a layer the clear had just deleted: the clear now waits for the canceled task to leave the layers. How many
    fall inside run() depends on the machine (said, not judged): s_layers_removed_while_called makes it certain."""
    pop, mro, bat = STORE_833
    panel_id = panel('Moments', [spatial(pop, [bat, mro], ['west'])])
    yield settled(1.0)
    path = os.path.join(tempfile.mkdtemp(prefix='fm_switch_'), 'moments.qgz')
    project.write(path)

    whole = in_a_run(0.0, lambda: None)
    run(panel_id, 'filter')
    yield lambda: whole['lasts'] and over()
    lasts = whole['lasts']
    run(panel_id, 'unfilter')
    yield settled(1.0, over)
    held, during = [], 0

    def clear():
        inside, started = engine_runs(), time.perf_counter()
        project.clear()
        return inside, time.perf_counter() - started

    alone = clear()[1]
    project.read(path)
    yield settled(1.0, lambda: registered(*STORE_833))
    for number in range(MOMENTS_833):
        cleared = in_a_run(lasts * number / MOMENTS_833, clear)
        run(panel_id, 'filter')
        yield lambda: cleared['done']
        during += cleared['done'][0][0]
        held.append(cleared['done'][0][1])
        opened = project.read(path)
        yield settled(1.0, lambda: registered(*STORE_833) and over())
        if not opened or any(subsets(*STORE_833).values()):
            break
    check(f'runner: the project cleared at {MOMENTS_833} moments of a pass, the next one opens without a filter',
          len(held) == MOMENTS_833 and opened and not any(subsets(*STORE_833).values()),
          (len(held), during, opened, subsets(*STORE_833)))
    info(f'the run() of the task lasts {lasts * 1000:.0f} ms; {during} clears of {len(held)} inside it; a clear holds the '
         f'main thread {statistics.median(held) * 1000:.0f} ms (median), {max(held) * 1000:.0f} ms at most, '
         f'{alone * 1000:.0f} ms without a task')
    remove(panel_id)
    yield settled(1.0)


def s_layers_removed_while_called():
    """#833, made certain: the worker calls its target over and over while QGIS takes the layers away. A canceled
    task is waited for, WORKERS_LEAVE_SECONDS at most; a layer still called then is deleted when the task ends."""
    pop, mro, bat = STORE_833
    path = os.path.join(tempfile.mkdtemp(prefix='fm_switch_'), 'called.qgz')
    project.write(path)
    bound = module('core.services.task_management_service').WORKERS_LEAVE_SECONDS
    engine = module('core.filter.filter_orchestrator').FilterOrchestrator
    genuine = engine.orchestrate_geometric_filter
    gestures = [('the project cleared', project.clear, 0.3),
                ('the project cleared, the worker slower than the wait', project.clear, bound + 1.0),
                ('the source removed', lambda: project.removeMapLayer(layer(pop).id()), 0.3),
                ('a target removed', lambda: project.removeMapLayer(layer(bat).id()), 0.5)]
    for title, gesture, busy in gestures:
        yield from dock_choose(pop, WEST_ONLY, [bat, mro], BUFFER)
        yield settled(1.0)
        called, seen, gone = layer(bat), {'calls': 0, 'begun': None, 'error': ''}, []
        called.destroyed.connect(lambda: gone.append(True))  # sip is not told of a layer that QGIS deletes itself

        def orchestrate(self, layer, **named):
            try:
                while layer is called and (seen['begun'] is None or time.time() < seen['begun'] + busy):
                    layer.subsetString(), layer.isValid(), layer.crs().authid(), layer.featureCount()
                    seen['calls'] += 1
                    time.sleep(0.001)
            except RuntimeError as error:
                seen['error'] = str(error)
            return genuine(self, layer=layer, **named)

        engine.orchestrate_geometric_filter = orchestrate
        try:
            dock().launchTaskEvent(False, 'filter')
            yield lambda: seen['calls'] > 20
            before, seen['begun'] = seen['calls'], time.time()
            gesture()
            waited, meanwhile = time.time() - seen['begun'], seen['calls'] - before
            deleted = bool(gone)
            yield settled(1.0)
        finally:
            engine.orchestrate_geometric_filter = genuine
        info(f'{title}: the main thread held {waited * 1000:.0f} ms, {meanwhile} calls of the worker meanwhile')
        waits = min(busy, bound) if 'target' not in title else 0.0
        check(f'FILTERING: {title} while the worker calls a target, QGIS goes on', not seen['error']
              and not (deleted and busy > waits) and waits <= waited < waits + 0.6, (seen, waited, deleted))
        if 'target' in title:
            check('FILTERING: the other target is filtered, the one removed is deleted once the task ends',
                  gone and names(mro) == touching(['west'], 'pop', 'mro', BUFFER), (gone, names(mro)))
        elif 'source' in title:
            check('FILTERING: the filter of a removed source is canceled', not layer(mro).subsetString()
                  and not layer(bat).subsetString(), subsets(mro, bat))
        else:
            check(f'FILTERING: {title}, no layer is left behind', gone and not project.mapLayers(),
                  (gone, len(project.mapLayers())))
        project.read(path)
        yield settled(1.0, lambda: registered(*STORE_833))


def s_editor_height():
    """PR 4: the embedded spatial form scrolls with the panel, whose Done remains on screen."""
    names_needed = ['pop_gpkg', 'bat_gpkg']
    if any(layer(name) is None for name in names_needed):
        print('SKIP   editor height: the GeoPackage layers are not loaded', flush=True)
        return None
    panel_id = panel('Editor', [spatial('pop_gpkg', ['bat_gpkg'], ())])
    yield settled(1.0)
    row_id = row_of(panel_id)['id']
    dialog = controller().edit_widget(panel_id, row_id)
    yield later(1.0)
    screen = dialog.screen() if hasattr(dialog, 'screen') else QApplication.primaryScreen()
    room = screen.availableGeometry()
    editor = dock()._fm_layout_editor
    save = editor.finish_button
    bottom = save.mapToGlobal(QPoint(0, save.height())).y()
    top = save.mapToGlobal(QPoint(0, 0)).y()
    info(f'editor height: screen {screen.geometry().width()}x{screen.geometry().height()}, available {room.height()} '
         f'from {room.top()}; dialog {dialog.width()}x{dialog.height()} at {top}, minimum hint '
         f'{dialog.minimumSizeHint().height()}, Save bottom {bottom}')
    check('editor height: the spatial form stays in the panel and Done stays on its screen',
          not dialog.isWindow() and dialog.buttons.isHidden() and dialog.isVisible()
          and save.isVisible() and room.top() <= top and bottom <= room.bottom() + 1,
          (top, bottom, room.top(), room.bottom(), dialog.height()))
    if editor.editing:
        editor.abandon()
    yield later(0.5)
    remove(panel_id)
    yield settled(1.0)


# --- setup and the order of the steps ----------------------------------------------------------------------------

def s_setup():
    window = iface.mainWindow()
    screen = QApplication.primaryScreen().availableGeometry()
    window.resize(min(1600, screen.width()), min(1000, screen.height()))
    window.show()
    work = tempfile.mkdtemp(prefix='fm_panel_spatial_')
    stores = {'GeoPackage': geopackage_store(work)}
    if not ONLY:
        native = spatialite_store(work)
        if native is None:
            print('SKIP   SpatiaLite: mod_spatialite cannot be loaded', flush=True)
        else:
            stores['SpatiaLite'] = native
        if PG:
            stores['PostGIS'] = postgis_store()
        else:
            print('SKIP   PostGIS: FM_PG is not set', flush=True)
    for label, layers in stores.items():
        project.addMapLayers(layers)
        check(f'{label}: the layers load', all(item.isValid() for item in layers)
              and [len(list(item.getFeatures())) for item in layers] == [len(POP), len(MRO), len(BAT)],
              [(item.name(), item.isValid()) for item in layers])
        STATE['stores'][label] = tuple(item.name() for item in layers)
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
    wanted = [name for names_ in STATE['stores'].values() for name in names_]
    return lambda: (dock() is not None and all(layer(name).id() in app().PROJECT_LAYERS for name in wanted)
                    and tasks_idle())


def s_plan():
    only = {'editor': [s_editor_height], 'switch': [s_project_changed_during_pass],
            'switch-filtering': [s_filtering_changed_during_task],
            'removed': [s_project_cleared_at_every_moment, s_layers_removed_while_called], 'targets': [s_targets_ticked],
            'reads': [s_reads_the_list], 'turn': [s_agent_turn_passes, s_agent_panel_order, s_agent_panel_meanwhile],
            'order': [s_agent_widget_order, s_session_widget_order], 'page': [s_agent_dashboard_page], 'protected': [s_agent_protected_layer],
            'single': [s_single_picker]}
    steps = only.get(ONLY, [])
    if not ONLY:
        for label, (pop, mro, bat) in STATE['stores'].items():
            steps += store_steps(label, pop, mro, bat)
        steps += [s_single_picker, s_list_and_expression, s_memory_source, s_targets_ticked, s_reads_the_list,
                  s_agent_panel, s_agent_turn_passes, s_agent_protected_layer, s_agent_panel_order, s_agent_widget_order,
                  s_session_widget_order, s_agent_dashboard_page, s_agent_panel_meanwhile, s_runner_checks,
                  s_editor_height, s_project_changed_during_pass, s_project_cleared_at_every_moment,
                  s_layers_removed_while_called]
    at = STEPS.index(s_plan) + 1
    STEPS[at:at] = steps


def s_finish():
    # The engine says critically the filter a provider refused: the failing step does it on purpose.
    errors = [error for error in STATE['errors'] if 'refused the filter' not in error]
    check('no Python error and no critical message of FilterMate', not errors, '; '.join(errors[:3]))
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
    if inspect.isgenerator(until):
        drive(index, until, None)
    else:
        wait(index, until, time.time(), lambda _done: QTimer.singleShot(300, lambda: run_step(index + 1)))


def drive(index, steps, sent):
    """A step written as a generator: each ``yield`` hands a condition to wait for (its result is sent back)."""
    try:
        until = steps.send(sent)
    except StopIteration:
        QTimer.singleShot(300, lambda: run_step(index + 1))
        return
    except Exception:
        check(f"{STEPS[index].__name__} raised", False, traceback.format_exc().strip().splitlines()[-1])
        print(traceback.format_exc(), flush=True)
        QTimer.singleShot(300, lambda: run_step(index + 1))
        return
    wait(index, until, time.time(), lambda done: drive(index, steps, done))


def wait(index, until, since, then):
    """Poll ``until`` every 250 ms, then go on with whether it held (a timeout is reported)."""
    done = True
    if until is not None:
        try:
            done = until()
        except Exception:
            done = False
        if not done and time.time() - since < STEP_TIMEOUT:
            QTimer.singleShot(250, lambda: wait(index, until, since, then))
            return
        if not done:
            print(f"   (timeout after {STEP_TIMEOUT:.0f}s waiting in {STEPS[index].__name__}: "
                  f"{STATE.get('waiting')})", flush=True)
    then(bool(done))


QTimer.singleShot(2000, run_step)
