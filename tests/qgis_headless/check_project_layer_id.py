# -*- coding: utf-8 -*-
"""A project whose layer ids were written by hand, in a real QGIS with its GUI (Xvfb): 2026-12-23.

QGIS makes the id of a layer it adds; for a layer of a project it reads, it takes the id the file says. A project
received from someone else can give a layer any id. The filter history of FilterMate wrote that id between two quotes
in its SQL, on a connection that had left the loading of extensions open: an id written for it ran as SQL there.

    docker run --init --rm -m 3g -v "$PWD:/src:ro" qgis/qgis:ltr bash -c \\
        'dbus-run-session -- xvfb-run -a -s "-screen 0 1600x1000x24" qgis --nologo --noversioncheck --lang en \\
         --profiles-path /tmp/profiles --code /src/tests/qgis_headless/check_project_layer_id.py'

With ``FM_PG`` (a libpq connection string, as ``check_native_entry.py``) the two layers are PostGIS tables; without
it, GeoPackage files. FilterMate writes a row of its filter history only when the source of the filter is a
PostgreSQL layer, but the store does not matter to the fault: the history has an index on (fk_project, layer_id),
so SQLite works out the id of a query before it looks for a row, on an empty table too. Seen on 2026-12-23, before
the fix: Filter and Unfilter read and write that history with bound values already; Reset did not (its DELETE
wrote the id in the SQL), so Reset ran what the id carried, GeoPackage and PostGIS alike.

1. Two layers are saved in a project (.qgs). In the file, their ids are replaced by ids that close the quote and
   call ``load_extension``; the project is read again: the ids QGIS gives are noted.
2. FilterMate opens on that project. FILTERING, through the dock: the west square chosen, the target ticked,
   Intersect. Reset at once, nothing filtered yet: nothing asked. Then Filter.
3. The filter is applied. Nothing asked SQLite for a library. PostGIS: the history keeps the step under the id as
   it is. The witness is harmless: the library named is the C maths library, already in the process, which is no
   extension of SQLite. Asked for it, SQLite answers « undefined symbol: sqlite3_m_init » (opened, then refused);
   with the loading shut it answers « not authorized »; with the id bound it is asked nothing.
4. Filter a second time: the history of the layer is read first, against the row of the first filter. Still nothing
   asked, and PostGIS has its second step after the first.
5. Unfilter: no error, and nothing asked.
6. Filter once more, then Reset: every feature is back, nothing asked, and PostGIS has no step left for the source.

Prints one PASS / FAIL / SKIP / NOTE line per check; QGIS exits with 1 when one failed.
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

from qgis.core import (
    Qgis, QgsApplication, QgsDataSourceUri, QgsFeature, QgsGeometry, QgsProject, QgsRectangle, QgsVectorFileWriter,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QSettings, Qt, QTimer
from qgis.PyQt.QtWidgets import QApplication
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
STORE = 'PostGIS' if PG else 'GeoPackage'
STEP_TIMEOUT = float(os.environ.get('FM_STEP_TIMEOUT', '90'))
STATE = {'results': [], 'errors': [], 'said': [], 'started': time.time(), 'made': {}, 'kept': False}
project = QgsProject.instance()

X0, Y0, UNIT = 700000.0, 6600000.0, 100.0
SOURCE, TARGET = ('src_pg', 'tgt_pg') if PG else ('src_gpkg', 'tgt_gpkg')
SOURCES = {'west': [(0, 0), (1, 0), (1, 1), (0, 1)], 'east': [(10, 0), (11, 0), (11, 1), (10, 1)]}
TARGETS = {'in_west': [(0.2, 0.2), (0.8, 0.2), (0.8, 0.8), (0.2, 0.8)],
           'in_east': [(10.2, 0.2), (10.8, 0.2), (10.8, 0.8), (10.2, 0.8)],
           'far': [(20, 0), (21, 0), (21, 1), (20, 1)]}
WEST_ONLY = "\"name\" = 'west'"
# What the file says instead of the ids QGIS made: the quote ends the text of the id, the call would run, the rest
# opens a text again. More than 10 characters: QGIS ignores a shorter id.
WITNESS = "load_extension('libm.so.6')"
IDS = {SOURCE: f"{SOURCE}_'||{WITNESS}||'_0001", TARGET: f"{TARGET}_'||{WITNESS}||'_0002"}
# What SQLite answers when a text asks it for a library: opened and refused, not found, or shut.
ASKED = ('undefined symbol', 'sqlite3_m_init', 'cannot open shared object', 'not authorized',
         'specified module could not be found')


def _show_exception(type_, value, tb, msg=None, messagebar=False, level=None):
    """qgis.utils.showException opens a modal dialog that would block the run: record and print instead."""
    text = ''.join(traceback.format_exception(type_, value, tb)).strip()
    STATE['errors'].append(f"{msg or ''} {text.splitlines()[-1] if text else value}".strip())
    print(f"   [Python exception] {msg or ''}\n{text}", flush=True)


qgis.utils.showException = _show_exception
QTimer.singleShot(8 * 60 * 1000, lambda: (print('FAIL   watchdog: not finished in 8 minutes', flush=True),
                                          os._exit(2)))


def _on_log(message, tag, level):
    STATE['said'].append(f"[{tag}] {message}")
    if tag == 'Python error' or (tag == 'FilterMate' and level == Qgis.MessageLevel.Critical):
        STATE['errors'].append(f"[{tag}] {message[:300]}")


QgsApplication.messageLog().messageReceived.connect(_on_log)


class _Said(logging.Handler):
    """Every line FilterMate logs: the refusal of a query is only said there."""

    def emit(self, record):
        try:
            STATE['said'].append(f"[{record.name}] {record.getMessage()}")
        except Exception:  # a line that cannot be formatted says nothing
            pass


_SAID = _Said(logging.DEBUG)
for _name in ('', 'FilterMate', 'FilterMate.Adapters.Repositories.History'):
    logging.getLogger(_name).addHandler(_SAID)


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


def asked():
    """The answers of SQLite to a text that asked it for a library since the last time this was read, each one once:
    a step that asked is the only one to fail for it."""
    new, STATE['asked up to'] = STATE['said'][STATE.get('asked up to', 0):], len(STATE['said'])
    return sorted({line[:240] for line in new if any(mark in line for mark in ASKED)})


def history_rows():
    """(layer_id, seq_order, subset_string) of the filter history of FilterMate, read on a connection of its own."""
    conn = sqlite3.connect(app().db_file_path)
    try:
        return conn.execute('SELECT layer_id, seq_order, subset_string FROM fm_subset_history '
                            'ORDER BY layer_id, seq_order, _updated_at').fetchall()
    finally:
        conn.close()


def steps_of(name):
    """The seq_order of the rows the history keeps for the layer ``name``, under the id the file gave it."""
    return [seq for layer_id, seq, _subset in history_rows() if layer_id == IDS[name]]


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


# --- the project ---------------------------------------------------------------------------------------------------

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


def geopackage_layers(work):
    layers = []
    for name, shapes in ((SOURCE, SOURCES), (TARGET, TARGETS)):
        path = os.path.join(work, name + '.gpkg')
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName = 'GPKG'
        options.layerName = name
        QgsVectorFileWriter.writeAsVectorFormatV3(memory(shapes), path, project.transformContext(), options)
        layers.append(QgsVectorLayer(f"{path}|layername={name}", name, 'ogr'))
    return layers


def sql(query):
    import psycopg2
    conn = psycopg2.connect(PG)
    try:
        with conn.cursor() as cur:
            cur.execute(query)
        conn.commit()
    finally:
        conn.close()


def postgis_layers():
    sql('CREATE EXTENSION IF NOT EXISTS postgis')
    sql('DROP SCHEMA IF EXISTS filter_mate_temp CASCADE')
    sql(f'DROP TABLE IF EXISTS public.{SOURCE}, public.{TARGET} CASCADE')
    layers = []
    for table, shapes in ((SOURCE, SOURCES), (TARGET, TARGETS)):
        sql(f'CREATE TABLE public.{table} (id serial PRIMARY KEY, name text, geom geometry(Polygon, 2154))')
        rows = ', '.join(f"('{name}', ST_GeomFromText('{polygon(points)}', 2154))" for name, points in shapes.items())
        sql(f'INSERT INTO public.{table} (name, geom) VALUES {rows}')
        sql(f'CREATE INDEX ON public.{table} USING GIST (geom); ANALYZE public.{table}')
        uri = QgsDataSourceUri(PG)
        uri.setDataSource('public', table, 'geom', '', 'id')
        layers.append(QgsVectorLayer(uri.uri(False), table, 'postgres'))
    return layers


def s_setup():
    window = iface.mainWindow()
    window.resize(1600, 1000)
    window.show()
    work = tempfile.mkdtemp(prefix='fm_received_')
    project.addMapLayers(postgis_layers() if PG else geopackage_layers(work))
    plain = os.path.join(work, 'plain.qgs')
    project.write(plain)
    with open(plain, encoding='utf-8') as handle:
        text = handle.read()
    for name, wanted in IDS.items():
        STATE['made'][name] = layer(name).id()
        text = text.replace(STATE['made'][name], wanted)
    received = os.path.join(work, 'received.qgs')
    with open(received, 'w', encoding='utf-8') as handle:
        handle.write(text)
    project.clear()
    read = project.read(received)
    source, target = layer(SOURCE), layer(TARGET)
    check('the project with its ids rewritten is read, its layers with their features',
          read and source is not None and target is not None and source.isValid() and target.isValid()
          and names(source) == set(SOURCES) and names(target) == set(TARGETS), (read, source, target))
    for name in (SOURCE, TARGET):
        found = layer(name)
        print(f"NOTE   QGIS {Qgis.QGIS_VERSION}: the id it made for {name} was {STATE['made'][name]!r}, the file "
              f"says {IDS[name]!r}, the layer read has {found.id() if found else None!r}", flush=True)
    STATE['kept'] = all(layer(name) is not None and layer(name).id() == IDS[name] for name in IDS)
    print(f"NOTE   QGIS gives the layers the ids the project file says: {STATE['kept']}", flush=True)
    iface.mapCanvas().setExtent(QgsRectangle(X0 - 500, Y0 - 500, X0 + 2600, Y0 + 700))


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

    def known():
        STATE['waiting'] = {'dock': dock() is not None,
                            'known': sorted(str(key)[:40] for key in getattr(app(), 'PROJECT_LAYERS', {}))}
        return (dock() is not None and all(layer(name).id() in app().PROJECT_LAYERS for name in IDS)
                and tasks_idle())
    return known


def s_known():
    check('FilterMate knows the two layers of the project under their ids',
          all(layer(name).id() in app().PROJECT_LAYERS for name in IDS), sorted(app().PROJECT_LAYERS))


def set_targets(target_names):
    model = dock().checkableComboBoxLayer_filtering_layers_to_filter.model()
    for row in range(model.rowCount()):
        item = model.item(row)
        wanted = any(item.text().startswith(name + ' [') for name in target_names)
        item.setCheckState(Qt.CheckState.Checked if wanted else Qt.CheckState.Unchecked)
    button = dock().pushButton_checkable_filtering_layers_to_filter
    if not button.isChecked():
        button.setChecked(True)


def s_pick():
    combo = dock().comboBox_filtering_current_layer
    combo.setLayer(layer(SOURCE))
    asked_at = {'at': time.time()}

    def picked():
        # Just after the dock opens it may put back the layer it opened on: pick again, as a user would.
        current = dock().current_layer
        if current is not None and current.name() == SOURCE:
            return True
        if time.time() - asked_at['at'] > 3.0:
            combo.setLayer(layer(TARGET))
            combo.setLayer(layer(SOURCE))
            asked_at['at'] = time.time()
        return False
    return settled(3.0, picked)


def s_select():
    d = dock()
    d.mGroupBox_exploring_custom_selection.setChecked(True)
    d.mFieldExpressionWidget_exploring_custom_selection.setExpression(WEST_ONLY)
    set_targets([TARGET])
    if not d.pushButton_checkable_filtering_geometric_predicates.isChecked():
        d.pushButton_checkable_filtering_geometric_predicates.setChecked(True)
    d.comboBox_filtering_geometric_predicates.deselectAllOptions()  # setCheckedItems only ticks
    d.comboBox_filtering_geometric_predicates.setCheckedItems(['Intersect'])

    def ready():
        filtering = app().PROJECT_LAYERS[layer(SOURCE).id()]['filtering']
        STATE['waiting'] = {'source features': len(d.get_current_features()[0] or []),
                            'targets': sorted(d.get_layers_to_filter() or []),
                            'predicates': filtering.get('geometric_predicates')}
        return (STATE['waiting']['source features'] == 1
                and STATE['waiting']['targets'] == [layer(TARGET).id()]
                and STATE['waiting']['predicates'] == ['Intersect'])
    return settled(2.0, ready)


def s_reset_first():
    """One click on Reset in the project just opened: no filter, no row in the history."""
    try:
        enabled = dock().widgets['ACTION']['RESET']['WIDGET'].isEnabled()
    except (KeyError, AttributeError, TypeError) as error:
        enabled = f'not read ({error!r})'
    print(f"NOTE   {STORE}, nothing filtered yet: the Reset button is enabled: {enabled}", flush=True)
    note_history('before the first Reset')
    QTimer.singleShot(1500, _answer_modal)
    dock().launchTaskEvent(False, 'reset')
    return settled(3.5)


def s_verify_reset_first():
    answers = asked()
    check('Reset in the project just opened, nothing filtered yet, asked SQLite for nothing', not answers,
          answers[:4])


def s_filter():
    check('FILTERING is ready: the west square, the target ticked, Intersect',
          STATE.get('waiting') and STATE['waiting'].get('source features') == 1
          and STATE['waiting'].get('targets') == [layer(TARGET).id()], STATE.get('waiting'))
    STATE['said before'] = len(STATE['said'])
    iface.messageBar().clearWidgets()
    dock().launchTaskEvent(False, 'filter')
    return settled(3.0, lambda: layer(TARGET).subsetString() != '')


def s_verify():
    source, target = layer(SOURCE), layer(TARGET)
    check('the filter is applied: the west square and the target inside it',
          names(source) == {'west'} and names(target) == {'in_west'},
          (sorted(names(source)), sorted(names(target)), source.subsetString()[:160], target.subsetString()[:160]))
    answers = asked()
    check('no text of a query asked SQLite for a library', not answers, answers[:4])
    note_history('after the first filter')
    if PG:
        check('PostGIS: the history keeps the step of the source under its id, as the text it is',
              steps_of(SOURCE) == [1], steps_of(SOURCE))


def note_history(when):
    rows = history_rows()
    print(f"NOTE   {STORE}, {when}: the history of FilterMate holds {len(rows)} row(s): "
          f"{[(layer_id, seq) for layer_id, seq, _subset in rows]}", flush=True)


def s_filter_again():
    iface.messageBar().clearWidgets()
    dock().launchTaskEvent(False, 'filter')
    return settled(3.0)


def s_verify_again():
    source, target = layer(SOURCE), layer(TARGET)
    check('filtered a second time, the layers keep the west square and the target inside it',
          names(source) == {'west'} and names(target) == {'in_west'},
          (sorted(names(source)), sorted(names(target)), source.subsetString()[:160], target.subsetString()[:160]))
    answers = asked()
    check('reading the history of a layer whose id calls a function asked SQLite for nothing', not answers,
          answers[:4])
    note_history('after the second filter')
    if PG:
        check('PostGIS: the second step comes after the first', steps_of(SOURCE) == [1, 2], steps_of(SOURCE))


def s_unfilter():
    dock().launchTaskEvent(False, 'unfilter')
    return settled(3.5)


def s_verify_unfilter():
    source, target = layer(SOURCE), layer(TARGET)
    print(f"NOTE   {STORE}, after Unfilter: source {sorted(names(source))} {source.subsetString()[:80]!r}, "
          f"target {sorted(names(target))} {target.subsetString()[:80]!r}", flush=True)
    answers = asked()
    check('Unfilter asked SQLite for nothing either', not answers, answers[:4])
    note_history('after Unfilter')


def s_filter_third():
    iface.messageBar().clearWidgets()
    dock().launchTaskEvent(False, 'filter')
    return settled(3.0, lambda: layer(TARGET).subsetString() != '')


def _answer_modal():
    """A question asked by Reset would stop the run: it is said, and answered yes."""
    modal = QApplication.activeModalWidget()
    if modal is not None:
        print(f"NOTE   Reset asked a question ({type(modal).__name__}: {modal.windowTitle()!r}): accepted", flush=True)
        accept = getattr(modal, 'accept', None)
        accept() if callable(accept) else modal.close()


def s_reset():
    note_history('before Reset')
    QTimer.singleShot(1500, _answer_modal)
    dock().launchTaskEvent(False, 'reset')
    return settled(3.5, lambda: layer(TARGET).subsetString() == '' and layer(SOURCE).subsetString() == '')


def s_verify_reset():
    source, target = layer(SOURCE), layer(TARGET)
    check('Reset gives every feature back',
          names(source) == set(SOURCES) and names(target) == set(TARGETS)
          and source.subsetString() == '' and target.subsetString() == '',
          (source.subsetString()[:160], target.subsetString()[:160]))
    answers = asked()
    check('Reset, which deletes the history of each layer by its id, asked SQLite for nothing', not answers,
          answers[:4])
    note_history('after Reset')
    if PG:
        check('PostGIS: Reset left no step of the source in the history', steps_of(SOURCE) == [], steps_of(SOURCE))


def s_finish():
    check('no Python error and no critical message of FilterMate', not STATE['errors'],
          '; '.join(STATE['errors'][:3]))
    failed = STATE['results'].count(False)
    print(f"\nchecks {len(STATE['results'])} failed {failed} in {time.time() - STATE['started']:.1f}s "
          f"(QGIS {Qgis.QGIS_VERSION}, {STORE}, ids of the file kept by QGIS: {STATE['kept']})", flush=True)
    os._exit(1 if failed else 0)  # the exit code of QGIS is the result


# s_pick and s_select come twice: the first Reset may put the choices of FILTERING back as they were.
STEPS = [s_setup, s_open_plugin, s_known, s_pick, s_select, s_reset_first, s_verify_reset_first, s_pick, s_select,
         s_filter, s_verify, s_filter_again, s_verify_again, s_unfilter, s_verify_unfilter, s_filter_third, s_reset,
         s_verify_reset, s_finish]


def run_step(index=0):
    step = STEPS[index]
    if step is s_open_plugin and not STATE['kept']:
        print('SKIP   QGIS did not keep the ids of the file: there is nothing to try with FilterMate', flush=True)
        index, step = STEPS.index(s_finish), s_finish
    STATE['waiting'] = None if step is not s_filter else STATE.get('waiting')
    print(f"-- {step.__name__} ({time.time() - STATE['started']:.1f}s)", flush=True)
    try:
        until = step()
    except Exception:
        check(f"{step.__name__} raised", False, traceback.format_exc().strip().splitlines()[-1])
        print(traceback.format_exc(), flush=True)
        until = None
        if step in (s_setup, s_open_plugin):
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
