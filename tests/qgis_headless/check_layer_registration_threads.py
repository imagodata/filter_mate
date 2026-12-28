"""The task that registers the layers reads none of them from its own thread (2026-12-21).

QGIS 4.5 crashed in ``QgsVectorLayer::displayExpression()`` called by the worker of ``LayersManagementEngineTask`` while
the main thread used the same layer. A layer of the project belongs to the main thread: what the task needs to know of
it is read there, when the task is created.

Run with the Python of an official QGIS image:
    QT_QPA_PLATFORM=offscreen python3 tests/qgis_headless/check_layer_registration_threads.py

``FM_PG_URI`` (a source of the postgres provider up to its password, a disposable database) adds PostgreSQL layers.

Real layers of several kinds are registered by the real ``run()`` in a worker thread. Every accessor of a layer, of its
provider and of the project is wrapped: a call made off the main thread on an object that lives there is a failure,
with the frames that made it. The line ``REGISTERED {...}`` holds what was registered, to compare two versions of the
plugin on the same layers (``FM_REPO``).
"""
import collections
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import traceback
import types

ROOT = Path(os.environ.get('FM_REPO') or Path(__file__).resolve().parents[2])
WORK = Path(tempfile.mkdtemp(prefix='fm-registration-threads-'))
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

from qgis.core import (  # noqa: E402
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsEditorWidgetSetup, QgsFeature, QgsField, QgsGeometry,
    QgsPointXY, QgsProject, QgsRasterLayer, QgsVectorDataProvider, QgsVectorFileWriter, QgsVectorLayer,
    QgsVectorLayerJoinInfo)
from qgis.PyQt.QtCore import QSettings, QThread, QVariant  # noqa: E402

QSettings.setDefaultFormat(QSettings.Format.IniFormat)
for scope in (QSettings.Scope.UserScope, QSettings.Scope.SystemScope):
    QSettings.setPath(QSettings.Format.IniFormat, scope, str(WORK / 'profile'))
app = QgsApplication([], False, str(WORK / 'profile'))
app.initQgis()
project = QgsProject.instance()
from filter_mate.config.config import ENV_VARS  # noqa: E402
ENV_VARS.update(PROJECT=project, PATH_ABSOLUTE_PROJECT=str(WORK),
                CONFIG_DATA={'APP': {'OPTIONS': {'RASTER': {'enabled': True}}}})
from filter_mate.core.tasks import layer_management_task as task_module  # noqa: E402
from filter_mate.infrastructure.database.spatialite_support import spatialite_connect  # noqa: E402

LayersManagementEngineTask = task_module.LayersManagementEngineTask
task_module.iface = types.SimpleNamespace(messageBar=lambda: types.SimpleNamespace(pushMessage=lambda *a, **k: None))
results = []


def check(label, condition, detail=None):
    results.append(bool(condition))
    print(('PASS ' if condition else 'FAIL ') + label +
          ((' ' + json.dumps(detail, default=str)) if detail is not None else ''), flush=True)


# --- the watch ------------------------------------------------------------------------------------------------------
LAYER = ('id', 'name', 'providerType', 'source', 'isValid', 'crs', 'dataProvider', 'type', 'extent', 'customProperty',
         'publicSource', 'metadata', 'styleManager', 'fields', 'featureCount', 'subsetString', 'isSpatial',
         'geometryType', 'wkbType', 'getFeatures', 'getFeature', 'sourceCrs', 'storageType',
         'primaryKeyAttributes', 'selectedFeatureCount', 'selectedFeatureIds', 'hasFeatures', 'sourceName',
         'isEditable', 'displayExpression', 'displayField', 'attributeList', 'editorWidgetSetup',
         'expressionField', 'uniqueValues', 'minimumValue', 'maximumValue', 'defaultValueDefinition',
         'actions', 'joinBuffer', 'vectorJoins', 'bandCount', 'renderer', 'attributeAlias', 'relatedLayers',
         'referencingRelations', 'hasSpatialIndex', 'editFormConfig', 'mapTipTemplate')
PROVIDER = ('geometryColumnName', 'dataSourceUri', 'uri', 'fields', 'featureCount', 'subsetString', 'isValid', 'name',
            'capabilities', 'pkAttributeIndexes', 'getFeatures', 'uniqueValues', 'storageType', 'crs', 'extent')
PROJECT = ('mapLayer', 'mapLayers', 'mapLayersByName', 'relationManager', 'readEntry', 'layerTreeRoot', 'crs',
           'transformContext', 'fileName', 'customVariables')
main_ident = threading.get_ident()
off_thread = collections.Counter()


def watch(cls, names):
    originals = [(name, getattr(cls, name)) for name in names if hasattr(cls, name)]
    for name, original in originals:
        def wrapped(self, *args, _name=name, _original=original, **kwargs):
            if threading.get_ident() != main_ident:
                try:
                    foreign = self.thread() != QThread.currentThread()
                except RuntimeError:
                    foreign = True
                if foreign:
                    frames, frame = [], sys._getframe(1)
                    while frame is not None and len(frames) < 3:
                        frames.append(f"{Path(frame.f_code.co_filename).name}:{frame.f_lineno} {frame.f_code.co_name}")
                        frame = frame.f_back
                    off_thread[f"{type(self).__name__}.{_name} < " + ' < '.join(frames)] += 1
            return _original(self, *args, **kwargs)
        setattr(cls, name, wrapped)


# --- the layers -----------------------------------------------------------------------------------------------------
def memory(name, fields, rows, geometry='Point?crs=EPSG:2154'):
    layer = QgsVectorLayer(geometry, name, 'memory')
    layer.dataProvider().addAttributes([QgsField(field, kind) for field, kind in fields])
    layer.updateFields()
    features = []
    for number, row in enumerate(rows):
        feature = QgsFeature(layer.fields())
        feature.setAttributes(list(row))
        if layer.isSpatial():
            feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(700000 + number, 6600000 + number)))
        features.append(feature)
    layer.dataProvider().addFeatures(features)
    layer.updateExtents()
    return layer


def on_disk(layer, name, driver, extension):
    path = str(WORK / f'{name}.{extension}')
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.layerName = driver, name
    QgsVectorFileWriter.writeAsVectorFormatV3(layer, path, project.transformContext(), options)
    return QgsVectorLayer(path, name, 'ogr')


def raster():
    from osgeo import gdal
    path = str(WORK / 'height.tif')
    data = gdal.GetDriverByName('GTiff').Create(path, 4, 4, 1, gdal.GDT_Float32)
    data.SetGeoTransform((700000, 1, 0, 6600000, 0, -1))
    data.GetRasterBand(1).Fill(12.5)
    data.FlushCache()
    del data
    layer = QgsRasterLayer(path, 'height', 'gdal')
    layer.setCrs(QgsCoordinateReferenceSystem('EPSG:2154'))
    return layer


def build():
    text, whole = QVariant.String, QVariant.Int
    states = memory('states', [('code', whole), ('libelle', text)], [(1, 'planned'), (2, 'done')], 'None')
    towns = memory('towns', [('label', text), ('population', whole)], [('a', 5), ('b', 5), ('c', 7)])
    empty_name = memory('empty_name', [('name', text), ('remark', text)], [('', 'x'), ('', 'y')])
    empty_name.setDisplayExpression('concat("name", "remark")')
    keyed = memory('keyed', [('code', text), ('ref_id', whole)], [('p', 1), ('q', 2)])
    related = memory('related', [('state', whole), ('ref_id', whole)], [(1, 1), (2, 2)])
    related.setEditorWidgetSetup(0, QgsEditorWidgetSetup('ValueRelation', {
        'Layer': states.id(), 'LayerName': 'states', 'Key': 'code', 'Value': 'libelle'}))
    related.setDisplayExpression('coalesce("state", 0)')  # not a filter: another field is looked for
    lost = memory('lost_relation', [('state', whole), ('comment', text)], [(1, 'x'), (2, 'y')])
    lost.setEditorWidgetSetup(0, QgsEditorWidgetSetup('ValueRelation', {
        'Layer': 'gone_1', 'LayerName': 'gone', 'Key': 'code', 'Value': 'libelle'}))
    lost.setDisplayExpression('coalesce("state", 0)')
    shown = memory('shown', [('code', text), ('town', text)], [('p', 'x')])
    shown.setDisplayExpression('"town"')
    computed = memory('computed', [('code', whole)], [(1,), (2,)])
    computed.addExpressionField("aggregate('towns', 'max', \"label\")", QgsField('label_max', text))
    filtered = on_disk(towns, 'filtered', 'GPKG', 'gpkg')
    filtered.setSubsetString('"population" = 5')
    joined = memory('joined', [('ref_id', whole), ('nom', text), ('remark', text)], [(1, '', 'x'), (2, '', 'y')])
    joined.setDisplayExpression('concat("nom", "remark")')
    join = QgsVectorLayerJoinInfo()
    join.setJoinLayer(states)
    join.setJoinFieldName('code')
    join.setTargetFieldName('ref_id')
    join.setUsingMemoryCache(True)
    joined.addJoin(join)
    for layer in (states, towns):  # the query of the virtual layer names them
        project.addMapLayer(layer)
    virtual = QgsVectorLayer('?query=SELECT "label", "population", geometry FROM towns', 'virtual', 'virtual')
    virtual.setDisplayExpression('concat("label", "population")')
    return [states, towns, empty_name, keyed, related, lost, shown, computed, filtered, joined, virtual,
            on_disk(towns, 'towns_gpkg', 'GPKG', 'gpkg'), on_disk(towns, 'towns_shp', 'ESRI Shapefile', 'shp'),
            on_disk(keyed, 'keyed_shp', 'ESRI Shapefile', 'shp'),
            QgsVectorLayer('/nowhere/missing.gpkg|layername=missing', 'missing', 'ogr'), raster()]


DATABASE = str(WORK / 'fixture.sqlite')


def database():
    connection = spatialite_connect(DATABASE)
    connection.execute("""CREATE TABLE fm_project_layers_properties (
        id VARYING CHARACTER(255) NOT NULL PRIMARY KEY, _updated_at DATETIME NOT NULL,
        fk_project VARYING CHARACTER(255) NOT NULL, layer_id VARYING CHARACTER(255) NOT NULL,
        meta_type VARYING CHARACTER(255) NOT NULL, meta_key VARYING CHARACTER(255) NOT NULL, meta_value TEXT,
        UNIQUE(fk_project, layer_id, meta_type, meta_key) ON CONFLICT REPLACE)""")
    connection.commit()
    connection.close()


def register(layers, known=None, reset=False):
    """What run() registers of ``layers`` in a worker, with the time the creation of the task held the main thread."""
    config = {'CURRENT_PROJECT': {'OPTIONS': {'LAYERS': {'LAYER_PROPERTIES_COUNT': 0}}}}
    started = time.perf_counter()
    task = LayersManagementEngineTask('Registration', 'add_layers', {'task': {
        'layers': layers, 'config_data': config, 'db_file_path': DATABASE, 'project_uuid': 'bench-project',
        'project_layers': known or {}, 'reset_all_layers_variables_flag': reset}})
    creation = (time.perf_counter() - started) * 1000
    outcome = {}
    worker = threading.Thread(target=lambda: outcome.update(returned=task.run()), daemon=True)
    worker.start()
    worker.join(60)
    if worker.is_alive():
        raise RuntimeError('registration worker did not end')
    task.finished(bool(outcome.get('returned')))
    app.processEvents()
    return task, outcome.get('returned'), creation


def by_name(registered):
    kept = {}
    for properties in registered.values():
        infos = {key: value for key, value in properties['infos'].items() if key != 'layer_id'}
        kept[infos['layer_name']] = {'infos': infos, 'exploring': properties['exploring']}
    return kept


def postgresql(uri):
    from osgeo import ogr
    ogr.UseExceptions()
    data = ogr.Open('PG:' + uri, 1)
    for statement in (
            'DROP SCHEMA IF EXISTS net CASCADE', 'CREATE SCHEMA net',
            'CREATE TABLE net.cable (code serial PRIMARY KEY, label text, geometrie geometry(Point, 2154))',
            "INSERT INTO net.cable (label, geometrie) SELECT 'c' || n, "
            'ST_SetSRID(ST_MakePoint(700000 + n, 6600000), 2154) FROM generate_series(1, 50) n',
            'CREATE VIEW net.cable_view AS SELECT * FROM net.cable'):
        data.ExecuteSQL(statement)
    del data
    layers = [QgsVectorLayer(f"{uri} key='code' srid=2154 type=Point table=\"net\".\"{table}\" (geometrie)", table,
                             'postgres') for table in ('cable', 'cable_view')]
    for layer in layers:
        layer.setDisplayExpression('coalesce("label", \'\')')  # another field is looked for: the features are read
        project.addMapLayer(layer)
    off_thread.clear()
    task, returned, _ = register(layers)
    registered = by_name(task.project_layers)
    print('REGISTERED_PG ' + json.dumps(registered, sort_keys=True), flush=True)
    check('PostgreSQL: the table and the view are registered with their schema, column and key',
          returned and all(layer.isValid() for layer in layers)
          and [(registered[name]['infos']['layer_schema'], registered[name]['infos']['layer_geometry_field'],
                registered[name]['infos']['primary_key_name'],
                registered[name]['exploring']['single_selection_expression'])
               for name in ('cable', 'cable_view')] == [('net', 'geometrie', 'code', 'label')] * 2, registered)
    check('PostgreSQL: no layer read from the worker', not off_thread, off_thread.most_common(40))


def main():
    for cls, names in ((QgsVectorLayer, LAYER), (QgsRasterLayer, LAYER), (QgsVectorDataProvider, PROVIDER),
                       (QgsProject, PROJECT)):
        watch(cls, names)
    database()
    layers = build()
    for layer in layers:
        project.addMapLayer(layer)
    ids = {layer.name(): layer.id() for layer in layers}

    task, returned, creation = register(layers)
    registered = by_name(task.project_layers)
    print('REGISTERED ' + json.dumps(registered, sort_keys=True), flush=True)
    check('the layers are registered, the table without geometry and the missing file left out',
          returned and task.exception is None
          and set(registered) == {layer.name() for layer in layers} - {'states', 'missing'},
          {'returned': returned, 'exception': repr(task.exception), 'registered': sorted(registered)})
    check('registering new layers: no layer of the project is read from the worker', not off_thread,
          off_thread.most_common(40))

    def shown(name):
        return registered.get(name, {}).get('exploring', {}).get('single_selection_expression')

    def key(name):
        return registered.get(name, {}).get('infos', {}).get('primary_key_name')

    check('the field shown is the one with values, the display expression or the related value',
          (shown('towns'), shown('empty_name'), shown('shown'), shown('related'))
          == ('"label"', 'remark', '"town"', 'represent_value("state")'),
          {name: shown(name) for name in registered})
    check('a relation to a layer that is not there is not shown', shown('lost_relation') == 'comment',
          shown('lost_relation'))
    check('the keys are the proven ones, the feature id without one',
          (key('keyed'), key('keyed_shp'), key('towns'), key('towns_gpkg'), key('towns_shp'))
          == ('ref_id', 'ref_id', '$id', 'fid', '$id'),
          {name: key(name) for name in registered})
    check('a layer with a join: the joined field named as a label is shown, the key of its own fields is proven',
          (shown('joined'), key('joined')) == ('states_libelle', 'ref_id'), (shown('joined'), key('joined')))
    check('a virtual layer is registered', shown('virtual') == 'label', (shown('virtual'), key('virtual')))
    check('the raster is registered with its reference system',
          registered.get('height', {}).get('infos', {}).get('layer_crs_authid') == 'EPSG:2154',
          registered.get('height', {}).get('infos'))

    off_thread.clear()
    task, returned, _ = register(layers)
    check('registering layers the database knows: same layers',
          returned and set(by_name(task.project_layers)) == set(registered),
          {'returned': returned, 'exception': repr(task.exception)})
    check('registering layers the database knows: no layer read from the worker', not off_thread,
          off_thread.most_common(40))

    # A key an older version stored: it is chosen again, which reads the layer
    connection = spatialite_connect(DATABASE)
    connection.execute("UPDATE fm_project_layers_properties SET meta_value = 'population' "
                       "WHERE meta_key = 'primary_key_name' AND layer_id = ?", (ids['towns'],))
    connection.execute("DELETE FROM fm_project_layers_properties WHERE layer_id = ? AND meta_key IN "
                       "('layer_provider_type', 'layer_geometry_type', 'layer_table_name')", (ids['towns_shp'],))
    connection.commit()
    connection.close()
    off_thread.clear()
    task, returned, _ = register(layers)
    known = by_name(task.project_layers)
    check('what an older version stored is completed and corrected',
          known['towns']['infos']['primary_key_name'] == '$id'
          and known['towns_shp']['infos']['layer_provider_type'] == 'ogr'
          and known['towns_shp']['infos']['layer_geometry_type'] == 'GeometryType.Point',
          {'towns': known['towns']['infos'], 'towns_shp': known['towns_shp']['infos']})
    check('completing what an older version stored: no layer read from the worker', not off_thread,
          off_thread.most_common(40))

    off_thread.clear()
    task, returned, _ = register(layers, known=dict(task.project_layers), reset=True)
    check('a fresh reload clears the variables of every layer', returned and task.exception is None,
          repr(task.exception))
    check('a fresh reload reads no layer and no project from the worker', not off_thread,
          off_thread.most_common(40))

    if os.environ.get('FM_PG_URI'):
        postgresql(os.environ['FM_PG_URI'])

    many = [memory(f'many_{number}', [(f'field_{index}', QVariant.String) for index in range(40)], [('x',) * 40] * 5)
            for number in range(100)]
    for layer in many:
        project.addMapLayer(layer, False)
    _, _, creation = register(many)
    print(f'INFO creating the task for 100 layers of 40 fields held the main thread {creation:.0f} ms', flush=True)


print(json.dumps({'qgis': Qgis.QGIS_VERSION, 'python': sys.version}), flush=True)
try:
    main()
except Exception:
    traceback.print_exc()
    results.append(False)
print(f'{sum(results)}/{len(results)} passed', flush=True)
sys.stdout.flush()
os._exit(0 if all(results) else 1)
