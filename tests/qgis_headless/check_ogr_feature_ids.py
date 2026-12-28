# -*- coding: utf-8 -*-
"""
The features a filter keeps in a file read by OGR whose feature ids are hidden, one by one, in a real QGIS.

2026-12-27 (analysis, E5): a layer without a proven unique key is filtered by the feature ids of QGIS, which were written
``fid IN (...)``. In a Shapefile or a GeoJSON that has a field named ``fid`` (a GeoPackage exported, layers merged), OGR
SQL reads that field, not the feature id: other features were kept, without a word. ``FID``, in capitals, is the feature
id there, but in a file whose field has exactly that name: nothing reads the feature id then. Each file here is filtered
by each path the plugin takes, and the NAMES of the features kept are compared with those that meet the zone:

- a spatial filter of the dock (``FilterOrchestrator._determine_subset_strategy``, then ``OGRExpressionBuilder``);
- the features chosen, by the executor alone (``AttributeFilterExecutor.build_feature_id_expression``, with the key the
  layer is registered with);
- the features chosen in EXPLORING (« One », « Several ») and in a panel, through the whole engine: the expression each
  of them writes, then ``FilterEngineTask``, for the layer itself and for a target (2026-12-28);
- the cross filter (``operations.cross_filter``: agent, Processing, Python API) from a vector and from a raster source.

A filter is right (the features of the zone, no other) or refused: a message that names the layer, and the layer keeps
showing what it showed. Which of the two is expected is written with each file.

Also: a view of a GeoPackage without a key (SQLite reads ``"fid"``, no column of it, as a text), with a filter, on a table
with an index, or whose "fid" repeats; a key proven through a filter then without it, before an edit then after it, kept by
an earlier version; keys that differ by the case of their letters only (OGR SQL compares texts without it), with accents,
or that are dates; a quote in the name of a key, AND NOT over more features than a file can list, a SpatiaLite table
without a key, and source features that cannot be read.

    docker run --rm -v "$PWD:/src:ro" qgis/qgis:ltr python3 /src/tests/qgis_headless/check_ogr_feature_ids.py

Prints one ``PASS`` / ``FAIL`` line per check and ``N passed, M failed``; exits with 1 when one fails. ``FM_REPO`` copies
another checkout of the plugin (to see the same checks before a change).
"""
import datetime
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import traceback
from types import SimpleNamespace
from unittest.mock import MagicMock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from osgeo import gdal, ogr, osr  # noqa: E402
from qgis.core import (  # noqa: E402
    Qgis, QgsApplication, QgsFeature, QgsField, QgsGeometry, QgsPointXY, QgsProject, QgsRasterLayer, QgsVectorFileWriter,
    QgsVectorLayer,
)
import qgis.utils  # noqa: E402

try:
    from qgis.PyQt.QtCore import QMetaType
    INTEGER = QMetaType.Type.Int
    QgsField('probe', INTEGER)
except (AttributeError, TypeError):  # before QGIS 3.38
    from qgis.PyQt.QtCore import QVariant
    INTEGER = QVariant.Int

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.environ.get('FM_REPO') or os.path.dirname(os.path.dirname(HERE))
PACKAGE = 'filter_mate'
EXCLUDED = ('.git', '.github', '.claude', '.serena', '_bmad', '_bmad-output', 'dist', 'build', 'scripts',
            'knowledge', 'website', 'tests', 'docs', 'logs', '__pycache__', '*.pyc', 'test_*.py')

COUNT = 12  # points on a line, 10 m apart, named p0..p11
ZONE = 'POLYGON((700025 6599995, 700065 6599995, 700065 6600005, 700025 6600005, 700025 6599995))'
IN_ZONE = ['p3', 'p4', 'p5', 'p6']
EVERY = sorted(f'p{i}' for i in range(COUNT))
REPEATED = [i // 2 + 1 for i in range(COUNT)]                         # layers merged: 1, 1, 2, 2...
EMPTY = [None if i % 4 == 3 else i + 1 for i in range(COUNT)]         # some without a value
FROM_ONE = [i + 1 for i in range(COUNT)]                              # a GeoPackage exported: unique, from 1
DAYS = [datetime.date(2026, 1, i + 1) for i in range(COUNT)]
EXACT, REFUSED = 'exact', 'refused'

app = QgsApplication([], True)
app.initQgis()
results = []


def check(name, condition, detail=''):
    results.append('PASS' if condition else 'FAIL')
    print(f"{results[-1]:<5} {name}" + (f": {detail}" if detail else ''), flush=True)
    return bool(condition)


def names(layer):
    return sorted(feature['name'] for feature in layer.getFeatures())


# --- data ------------------------------------------------------------------------

def write_file(path, driver, columns, count=COUNT, options=()):
    """``count`` points with their name and the ``columns`` ({field: values}), read back by its path."""
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(2154)
    source = ogr.GetDriverByName(driver).CreateDataSource(path)
    layer = source.CreateLayer('points', srs, ogr.wkbPoint, list(options))
    kinds = {str: ogr.OFTString, datetime.date: ogr.OFTDate}
    for name, values in columns.items():
        layer.CreateField(ogr.FieldDefn(name, kinds.get(type(values[0]), ogr.OFTInteger)))
    layer.CreateField(ogr.FieldDefn('name', ogr.OFTString))
    layer.StartTransaction()
    for index in range(count):
        feature = ogr.Feature(layer.GetLayerDefn())
        for name, values in columns.items():
            if isinstance(values[index], datetime.date):
                feature.SetField(name, *values[index].timetuple()[:3], 0, 0, 0, 0)
            elif values[index] is not None:
                feature.SetField(name, values[index])
        feature.SetField('name', f'p{index}')
        feature.SetGeometry(ogr.CreateGeometryFromWkt(f'POINT({700000 + 10 * index} 6600000)'))
        layer.CreateFeature(feature)
    layer.CommitTransaction()
    layer = source = None
    return path


def add_view(path, name, columns):
    """A view of the table ``points``, declared to the GeoPackage as a layer."""
    connection = sqlite3.connect(path)
    connection.execute(f'CREATE VIEW {name} AS SELECT {columns} FROM points')
    connection.execute("INSERT INTO gpkg_contents (table_name, identifier, data_type, srs_id) "
                       f"SELECT '{name}', '{name}', 'features', srs_id FROM gpkg_contents WHERE table_name = 'points'")
    connection.execute("INSERT INTO gpkg_geometry_columns SELECT "
                       f"'{name}', column_name, geometry_type_name, srs_id, z, m FROM gpkg_geometry_columns "
                       "WHERE table_name = 'points'")
    connection.commit()
    connection.close()
    return f'{path}|layername={name}'


def write_raster(path):
    """Pixels of 10 m around the points, 1 in the zone and 0 elsewhere."""
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(2154)
    raster = gdal.GetDriverByName('GTiff').Create(path, COUNT, 1, 1, gdal.GDT_Byte)
    raster.SetProjection(srs.ExportToWkt())
    raster.SetGeoTransform((699995, 10, 0, 6600005, 0, -10))
    raster.GetRasterBand(1).WriteRaster(0, 0, COUNT, 1, bytes(1 if f'p{i}' in IN_ZONE else 0 for i in range(COUNT)))
    raster = None
    return path


def zone_layer(wkt=ZONE):
    layer = QgsVectorLayer('Polygon?crs=EPSG:2154&field=label:string', 'zone', 'memory')
    feature = QgsFeature(layer.fields())
    feature.setAttributes(['zone'])
    feature.setGeometry(QgsGeometry.fromWkt(wkt))
    layer.dataProvider().addFeatures([feature])
    return layer


# --- the paths -------------------------------------------------------------------

class _Parent:
    """The task as FilterOrchestrator sees it: its operator for the targets."""

    def __init__(self, operator):
        self.operator = operator
        self.warning_messages, self.notes = [], []

    def _get_combine_operator(self):
        return self.operator

    def _store_warning_message(self, message):
        self.warning_messages.append(message)

    def _note_result(self, why, layer_ids=None, warn=False):  # beside the counts, and in the message bar when asked
        self.notes.append(why)
        if warn:
            self._store_warning_message(why)


def spatial(layer, operator=None, wkt=ZONE):
    """What a filter task does to a target read by the OGR backend. Returns what is said to the user ('' when filtered)."""
    from filter_mate.core.filter.filter_orchestrator import BackendFactory, FilterOrchestrator
    from filter_mate.infrastructure.database.sql_utils import safe_set_subset_string
    orchestrator = FilterOrchestrator(
        task_parameters={}, subset_queue_callback=lambda target, subset: safe_set_subset_string(target, subset),
        parent_task=_Parent(operator), get_predicates_callback=lambda: {'ST_Intersects': 'ST_Intersects'})
    old_subset, combine_operator = orchestrator._determine_subset_strategy(layer)
    backend = BackendFactory.get_backend('ogr', layer, orchestrator.task_parameters)
    source = zone_layer(wkt)
    expression = backend.build_expression(layer_props={'layer_name': layer.name()},
                                          predicates={'ST_Intersects': True}, source_geom=source)
    if backend.apply_filter(layer, expression, old_subset, combine_operator):
        return ''
    return ' '.join(backend.user_warnings) or 'NOTHING SAID'


def registered_key(layer):
    """(name, index, type, numeric): the key the layer is registered with, in a task of its own."""
    from filter_mate.core.tasks.layer_management_task import LayersManagementEngineTask
    task = type('KeyTask', (LayersManagementEngineTask,),
                {'__init__': lambda self: None, 'isCanceled': lambda self: False})()
    return task.search_primary_key_from_layer(layer)


def chosen(layer):
    """The features of the zone chosen in EXPLORING, listed by the key of the layer."""
    from filter_mate.core.tasks.executors.attribute_filter_executor import AttributeFilterExecutor
    from filter_mate.infrastructure.database.sql_utils import safe_set_subset_string
    key = registered_key(layer)
    executor = AttributeFilterExecutor(layer, 'spatialite' if layer.providerType() == 'spatialite' else 'ogr', key[0],
                                       combine_operator=None)
    features = [feature for feature in layer.getFeatures() if feature['name'] in IN_ZONE]
    expression = executor.build_feature_id_expression(features, is_numeric=key[3])
    if not expression:
        return executor.last_refusal or 'NOTHING SAID'
    return '' if safe_set_subset_string(layer, expression) else 'NOTHING SAID'


def crossed(source, **options):
    def path(layer):
        from filter_mate.adapters.public_api import operations
        QgsProject.instance().addMapLayer(layer, False)
        report = operations.cross_filter(source, [layer], selected_only=False, **options)
        said = '' if layer.id() in report.done and not report.error else ' '.join(
            [report.error] + [f'{name}: {reason}' for name, reason in report.failed.items() if reason]).strip() \
            or 'NOTHING SAID'
        QgsProject.instance().takeMapLayer(layer)
        return said
    return path


STATE = {}  # what native_filter_parameters takes from the plugin


def plugin_state(work):
    """What the plugin sets when it opens: its configuration, and its database for the project."""
    from filter_mate.adapters.database_manager import DatabaseManager
    from filter_mate.config.config import ENV_VARS
    with open(os.path.join(REPO, 'config', 'config.default.json'), encoding='utf-8') as file:
        STATE['config_data'] = json.load(file)
    ENV_VARS.update(PROJECT=QgsProject.instance(), PATH_ABSOLUTE_PROJECT=work, CONFIG_DATA=STATE['config_data'])
    database = DatabaseManager(work, QgsProject.instance())
    check("The database of the plugin", database.initialize_database(STATE['config_data'])[0], database.project_uuid)
    STATE.update(db_file_path=database.db_file_path, project_uuid=str(database.project_uuid), session_id='bench',
                 options=STATE['config_data']['CURRENT_PROJECT']['OPTIONS'])


def entries(*layers):
    """The PROJECT_LAYERS entry of each layer, as its registration builds it."""
    from filter_mate.core.tasks.layer_management_task import LayersManagementEngineTask
    task = LayersManagementEngineTask('registration', 'add_layers', {'task': {}})
    task.CONFIG_DATA = STATE['config_data']
    return {layer.id(): task._build_new_layer_properties(layer, task.search_primary_key_from_layer(layer)) for layer in layers}


def one(layer, known, wanted):
    """« One » in EXPLORING: (the features, the expression it writes)."""
    return _explored(layer, known, next(feature for feature in layer.getFeatures() if feature['name'] == wanted[0]))


def several(layer, known, wanted):
    """« Several » in EXPLORING: its list holds the key of each feature, or its number in QGIS."""
    return _explored(layer, known, _rows(layer, known, wanted))


def panel(layer, known, wanted):
    """The choice a panel keeps: the same keys."""
    from filter_mate.adapters.native_filter.choice import MULTIPLE, read_choice
    reading = read_choice(layer, known[layer.id()]['infos'], MULTIPLE, keys=[key for _name, key in _rows(layer, known, wanted)])
    return reading.features, reading.expression


def written(expression):
    """An expression written by the user in EXPLORING, whose features are sent with it."""
    def choose(layer, known, wanted):
        from filter_mate.adapters.native_filter.choice import features_matching
        return features_matching(layer, expression), expression
    return choose


def _rows(layer, known, wanted):
    key = known[layer.id()]['infos']['primary_key_name']
    field = layer.fields().indexOf(key) >= 0
    return [[feature['name'], feature[key] if field else feature.id()] for feature in layer.getFeatures()
            if feature['name'] in wanted]


def _explored(layer, known, chosen_input):
    from filter_mate.ui.controllers.exploring_controller import ExploringController
    controller = SimpleNamespace(_dockwidget=SimpleNamespace(current_layer=layer, PROJECT_LAYERS=known),
                                 _choice_layer=lambda: layer)
    return ExploringController.get_exploring_features(controller, chosen_input, identify_by_primary_key_name=True)


def engine(layer, target, known, features, expression):
    """The filter of FILTERING on these features, for the layer and the target it meets. Returns what is said."""
    from filter_mate.adapters.native_filter.choice import ChoiceReading
    from filter_mate.adapters.native_filter.parameters import native_filter_parameters
    from filter_mate.core.tasks.filter_task import FilterEngineTask
    settings = {'has_layers_to_filter': True, 'layers_to_filter': [target.id()], 'has_geometric_predicates': True,
                'geometric_predicates': ['Intersect'], 'has_buffer_value': False, 'buffer_value': 0.0,
                'has_combine_operator': False}
    bar = qgis.utils.iface.messageBar()
    bar.reset_mock()
    task = FilterEngineTask('filter', 'filter', native_filter_parameters(
        layer, ChoiceReading(features=features, expression=expression), settings, project_layers=known,
        project=QgsProject.instance(), **STATE))
    done = {}
    worker = threading.Thread(target=lambda: done.update(result=task.run()), daemon=True)
    worker.start()
    while worker.is_alive():
        worker.join(0.02)
        app.processEvents()
    task.finished(bool(done.get('result')))
    app.processEvents()
    return [text for call in bar.method_calls for text in call.args if isinstance(text, str) and text != 'FilterMate']


def forget():
    """Nothing is known of any layer, as in a project just opened."""
    from filter_mate.adapters.qgis.source_capability_probe import clear_capability_cache
    clear_capability_cache()


def outcome(label, layer, path, expected, wanted=IN_ZONE):
    """The path keeps exactly ``wanted`` (EXACT), or refuses and leaves the layer as it was (REFUSED)."""
    before = names(layer)
    try:
        said = path(layer)
    except Exception as exc:
        traceback.print_exc()
        check(f"{label}: no error", False, f"{type(exc).__name__}: {exc}")
        return
    kept, subset = names(layer), layer.subsetString()
    if said:
        right = expected == REFUSED and kept == before and layer.name() in said
    else:
        right = expected == EXACT and kept == sorted(wanted)
    check(f"{label}: {expected}", right,
          f"refused, {said!r}" if said else f"keeps {kept} by {subset[:90]!r}" + (f", not {sorted(wanted)}" if not right else ''))
    layer.setSubsetString('')


# --- scenarios -------------------------------------------------------------------

def files(work, paths):
    """Each file by each path."""
    cases = [
        ('Shapefile, repeated fid', 'ESRI Shapefile', 'shp', {'fid': REPEATED}, EXACT),
        ('Shapefile, fid with empty values', 'ESRI Shapefile', 'shp', {'fid': EMPTY}, EXACT),
        ('GeoJSON, repeated fid', 'GeoJSON', 'geojson', {'fid': REPEATED}, EXACT),
        ('GeoJSON, fid with empty values', 'GeoJSON', 'geojson', {'fid': EMPTY}, EXACT),
        ('FlatGeobuf, repeated fid', 'FlatGeobuf', 'fgb', {'fid': REPEATED}, EXACT),
        # nothing reads the feature id next to a field FID
        ('Shapefile, repeated FID', 'ESRI Shapefile', 'shp', {'FID': REPEATED}, REFUSED),
        ('Shapefile, FID with empty values', 'ESRI Shapefile', 'shp', {'FID': EMPTY}, REFUSED),
        ('GeoJSON, repeated FID', 'GeoJSON', 'geojson', {'FID': REPEATED}, REFUSED),
        ('Shapefile, unique FID', 'ESRI Shapefile', 'shp', {'FID': FROM_ONE}, EXACT),
        ('Shapefile, repeated FID and a unique id', 'ESRI Shapefile', 'shp', {'FID': REPEATED, 'id': FROM_ONE}, EXACT),
        # the files that were right
        ('Shapefile, repeated fid and a unique id', 'ESRI Shapefile', 'shp', {'fid': REPEATED, 'id': FROM_ONE}, EXACT),
        ('Shapefile, unique fid', 'ESRI Shapefile', 'shp', {'fid': FROM_ONE}, EXACT),
        ('GeoJSON, unique fid', 'GeoJSON', 'geojson', {'fid': FROM_ONE}, EXACT),
        ('Shapefile, no field fid', 'ESRI Shapefile', 'shp', {'num': REPEATED}, EXACT),
        ('GeoJSON, no field fid', 'GeoJSON', 'geojson', {'num': REPEATED}, EXACT),
    ]
    for number, (label, driver, extension, columns, expected) in enumerate(cases):
        path = write_file(os.path.join(work, f'file{number}.{extension}'), driver, columns)
        for said, run in paths.items():
            forget()
            outcome(f"{label}, {said}", QgsVectorLayer(path, f'file{number}', 'ogr'), run, expected)
    # a virtual field: no field of the file, so "fid" is the feature id to OGR SQL, whatever its values
    for name in ('fid', 'FID'):
        for said, run in paths.items():
            forget()
            layer = QgsVectorLayer(path, f'virtual_{name}', 'ogr')
            layer.addExpressionField('to_int(substr("name", 2)) + 1', QgsField(name, INTEGER))
            outcome(f"GeoJSON, virtual field {name}, {said}", layer, run, EXACT)


def geopackages(work, paths):
    """A table (its key is declared) and views of a GeoPackage."""
    path = write_file(os.path.join(work, 'views.gpkg'), 'GPKG', {'num': REPEATED})
    cases = [('GeoPackage table', f'{path}|layername=points', EXACT),
             ('GeoPackage view with its fid', add_view(path, 'with_fid', 'fid, geom, num, name'), EXACT),
             ('GeoPackage view without a key', add_view(path, 'no_key', 'geom, num, name'), REFUSED),
             ('GeoPackage view without a key, with a unique id', add_view(path, 'other_id', 'geom, num, fid AS my_id, name'),
              EXACT)]
    for label, uri, expected in cases:
        layer = QgsVectorLayer(uri, uri.rsplit('=', 1)[1], 'ogr')
        print(f"INFO  {label}: key declared {[layer.fields().at(i).name() for i in layer.primaryKeyAttributes()]}, "
              f"ids {[feature.id() for feature in layer.getFeatures()][:3]}, subset by \"fid\" taken: "
              f"{layer.setSubsetString(chr(34) + 'fid' + chr(34) + ' IN (1, 2)')} -> {len(names(layer))}", flush=True)
        for said, run in paths.items():
            forget()
            outcome(f"{label}, {said}", QgsVectorLayer(uri, uri.rsplit('=', 1)[1], 'ogr'), run, expected)


def renumbered_views(work, paths):
    """Views whose ids are the rows of the answer: through a filter, or where SQLite reads the key by an index, the same
    number is another feature (2026-12-28). The names kept say whether each number met its own key."""
    path = write_file(os.path.join(work, 'renumbered.gpkg'), 'GPKG', {'rank': FROM_ONE[::-1], 'num': REPEATED})
    connection = sqlite3.connect(path)
    connection.execute('CREATE INDEX points_rank ON points (rank)')  # (rank, fid): read by it for fid alone
    connection.commit()
    connection.close()
    keyed = add_view(path, 'keyed', 'geom, fid AS my_id, name')
    keyless = add_view(path, 'keyless', 'geom, num, name')
    layer = QgsVectorLayer(keyed, 'keyed', 'ogr')
    connection = sqlite3.connect(path)
    by_key = [key for key, in connection.execute('SELECT my_id FROM keyed')]
    connection.close()
    print(f"INFO  the view read for its key alone gives {by_key}, as many rows in another order: "
          f"{by_key != sorted(by_key)}", flush=True)
    for said, run in paths.items():
        forget()
        outcome(f"GeoPackage view on an indexed table, {said}", layer, run, EXACT)
    shown = "\"name\" IN ('p1', 'p3', 'p5', 'p7')"
    for uri, expected in ((keyed, EXACT), (keyless, REFUSED)):
        for operator, wanted in (('AND', ['p3', 'p5']), ('AND NOT', ['p1', 'p7']), ('OR', ['p1'] + IN_ZONE + ['p7'])):
            forget()
            layer = QgsVectorLayer(uri, uri.rsplit('=', 1)[1], 'ogr')
            layer.setSubsetString(shown)
            outcome(f"GeoPackage view {layer.name()}, already filtered, {operator}", layer,
                    lambda target: spatial(target, operator), expected, wanted)
    for said in ('features chosen', 'cross filter'):
        forget()
        layer = QgsVectorLayer(keyed, 'keyed', 'ogr')
        layer.setSubsetString("\"name\" IN ('p1', 'p3', 'p4', 'p5', 'p6', 'p7')")
        outcome(f"GeoPackage view, already filtered, {said}", layer, paths[said], EXACT)

    # a join gives several rows to a feature: GDAL takes "fid" for the key all the same
    twice = '(fid + 1) / 2 AS fid, geom, name'
    for name, columns, expected in (('repeated_fid', twice, REFUSED), ('repeated_fid_and_id', twice + ', fid AS my_id', EXACT)):
        uri = add_view(path, name, columns)
        for said, run in paths.items():
            forget()
            outcome(f"GeoPackage view, {name}, {said}", QgsVectorLayer(uri, name, 'ogr'), run, expected)


def through_the_engine(work):
    """EXPLORING and a panel, then the filter task, as the plugin does."""
    points = {'num': REPEATED}
    target = QgsVectorLayer(write_file(os.path.join(work, 'target.gpkg'), 'GPKG', points) + '|layername=points', 'target', 'ogr')
    views = write_file(os.path.join(work, 'chosen.gpkg'), 'GPKG', points)

    def shapefile(name, columns):
        return QgsVectorLayer(write_file(os.path.join(work, f'{name}.shp'), 'ESRI Shapefile', columns), name, 'ogr')

    def computed():
        layer = shapefile('chosen_virtual', points)
        layer.addExpressionField('to_int(substr("name", 2))', QgsField('fid', INTEGER))
        return layer
    cases = [
        ('Shapefile without a key', lambda: shapefile('chosen_none', points), EXACT),
        ('Shapefile, repeated fid', lambda: shapefile('chosen_fid', {'fid': REPEATED}), EXACT),
        ('Shapefile, repeated FID', lambda: shapefile('chosen_FID', {'FID': REPEATED}), REFUSED),
        ('Shapefile, unique id', lambda: shapefile('chosen_id', {'id': FROM_ONE}), EXACT),
        ('Shapefile, virtual field fid', computed, EXACT),
        ('GeoJSON, repeated fid', lambda: QgsVectorLayer(
            write_file(os.path.join(work, 'chosen.geojson'), 'GeoJSON', {'fid': REPEATED}), 'chosen_json', 'ogr'), EXACT),
        ('GeoPackage table', lambda: QgsVectorLayer(f'{views}|layername=points', 'chosen_table', 'ogr'), EXACT),
        ('GeoPackage view without a key', lambda: QgsVectorLayer(
            add_view(views, 'chosen_no_key', 'geom, num, name'), 'chosen_no_key', 'ogr'), REFUSED),
        ('GeoPackage view with a unique id', lambda: QgsVectorLayer(
            add_view(views, 'chosen_id', 'geom, num, fid AS my_id, name'), 'chosen_view_id', 'ogr'), EXACT),
    ]
    project = QgsProject.instance()
    project.addMapLayer(target, False)
    choices = {'One': (one, IN_ZONE[:1]), 'Several': (several, IN_ZONE), 'a panel': (panel, IN_ZONE)}
    for label, make, expected in cases:
        layer = make()
        project.addMapLayer(layer, False)
        for said, (choose, wanted) in choices.items():
            forget()
            engine_outcome(f"{label}, {said}", layer, target, choose, wanted, expected)
        project.takeMapLayer(layer)
    # an expression only QGIS reads: the features it keeps are listed
    layer = shapefile('chosen_length', points)
    layer.addExpressionField('to_int(substr("name", 2))', QgsField('rank', INTEGER))
    project.addMapLayer(layer, False)
    for expression in ('"rank" BETWEEN 3 AND 6', '$id >= 3 AND $id <= 6'):
        forget()
        engine_outcome(f"Shapefile, the expression {expression}", layer, target, written(expression), IN_ZONE, EXACT)
    project.takeMapLayer(layer)
    project.takeMapLayer(target)


def engine_outcome(label, layer, target, choose, wanted, expected):
    """The layer and the target keep exactly ``wanted``, or both keep what they showed and the user is told why."""
    try:
        known = entries(layer, target)
        features, expression = choose(layer, known, wanted)
        said = engine(layer, target, known, features, expression)
    except Exception as exc:
        traceback.print_exc()
        check(f"{label}: no error", False, f"{type(exc).__name__}: {exc}")
        return
    kept, met = names(layer), names(target)
    told = any(layer.name() in text for text in said)
    right = kept == met == sorted(wanted) if expected == EXACT else kept == met == EVERY and told
    check(f"{label}: {expected}", right,
          f"chosen by {expression!r}: keeps {kept} by {layer.subsetString()[:80]!r}, the target {met}; says {said}")
    layer.setSubsetString('')
    target.setSubsetString('')


def edited(work):
    """A key proven, then the data of the layer changed."""
    path = write_file(os.path.join(work, 'edited.shp'), 'ESRI Shapefile', {'id': FROM_ONE})
    layer = QgsVectorLayer(path, 'edited', 'ogr')
    QgsProject.instance().addMapLayer(layer, False)
    forget()
    try:
        from filter_mate.adapters.qgis.key_verdicts import KeyVerdicts
        verdicts = KeyVerdicts()
    except ImportError:  # before 2026-12-28: nothing followed the layers
        verdicts = None
    from filter_mate.adapters.qgis.source_capability_probe import key_field_is_unique

    def change(value):
        layer.startEditing()
        point = next(feature for feature in layer.getFeatures() if feature['name'] == 'p7')
        layer.changeAttributeValue(point.id(), layer.fields().indexOf('id'), value)
        check(f"The id of p7 is {value}, saved", layer.commitChanges(), layer.commitErrors())
    check("The key proven", registered_key(layer)[0] == 'id')
    said = []
    layer.dataChanged.connect(lambda: said.append(layer.subsetString()))
    for subset in ("\"name\" = 'p1'", "\"name\" = 'p2'", ''):
        layer.setSubsetString(subset)
    check("Three filters leave it known", key_field_is_unique(layer, 'id', scan=False) is True,
          f"dataChanged said {len(said)} times")
    change(7)  # that of p6, in the zone
    outcome("An id repeated by an edit, spatial filter", layer, spatial, EXACT)
    outcome("An id repeated by an edit, features chosen", layer, chosen, EXACT)
    change(8)
    key = registered_key(layer)[0]
    check("An id put right by an edit is the key again", key == 'id', key)
    if verdicts is not None:
        verdicts.teardown()
    QgsProject.instance().takeMapLayer(layer)


def kept_keys(work):
    """The key a project keeps from an earlier version."""
    from filter_mate.core.tasks.layer_management_task import LayersManagementEngineTask
    task = type('KeyTask', (LayersManagementEngineTask,),
                {'__init__': lambda self: None, 'isCanceled': lambda self: False})()
    path = write_file(os.path.join(work, 'kept.shp'), 'ESRI Shapefile', {'FID': FROM_ONE})
    plain = write_file(os.path.join(work, 'kept_none.shp'), 'ESRI Shapefile', {'num': REPEATED})
    view = add_view(write_file(os.path.join(work, 'kept.gpkg'), 'GPKG', {'num': REPEATED}), 'kept_view',
                    '(fid + 1) / 2 AS fid, geom, name, fid AS my_id')
    for label, uri, virtual, stored, expected in (
            ('the number of the features, where a field tells them apart', path, False, '$id', 'FID'),
            ('the number of the features, with nothing better', plain, False, '$id', '$id'),
            ('a virtual field', plain, True, 'fid', '$id'),
            ('the "fid" of a view, which repeats', view, False, 'fid', 'my_id')):
        forget()
        layer = QgsVectorLayer(uri, 'kept', 'ogr')
        if virtual:
            layer.addExpressionField('to_int(substr("name", 2)) + 1', QgsField('fid', INTEGER))
        variables = {'infos': {'primary_key_name': stored, 'primary_key_idx': layer.fields().indexOf(stored),
                               'primary_key_type': 'Integer', 'primary_key_is_numeric': True}}
        task._migrate_unreliable_primary_key(variables, layer)
        check(f"A project that keeps {label}", variables['infos']['primary_key_name'] == expected,
              f"{stored} -> {variables['infos']['primary_key_name']}")


def read_through_a_filter(work, paths):
    """The key of a file first read under a filter: proven on the whole file, and still known without the filter."""
    path = write_file(os.path.join(work, 'opened.shp'), 'ESRI Shapefile', {'FID': FROM_ONE})
    repeated = write_file(os.path.join(work, 'repeated.shp'), 'ESRI Shapefile', {'FID': REPEATED})
    for said, run in paths.items():
        forget()
        layer = QgsVectorLayer(path, 'opened', 'ogr')
        layer.setSubsetString("\"name\" IN ('p1', 'p3', 'p5', 'p7')")
        registered_key(layer)
        layer.setSubsetString('')
        outcome(f"Registered under a filter, then without it, {said}", layer, run, EXACT)
        forget()
        layer = QgsVectorLayer(repeated, 'repeated', 'ogr')
        layer.setSubsetString("\"name\" IN ('p1', 'p3', 'p5', 'p7')")  # one of each pair: unique in the filter only
        registered_key(layer)
        layer.setSubsetString('')
        outcome(f"Repeated FID registered under a filter that hides it, then without it, {said}", layer, run, REFUSED)
    forget()
    layer = QgsVectorLayer(path, 'opened', 'ogr')
    layer.setSubsetString("\"name\" IN ('p1', 'p3', 'p5', 'p7')")
    outcome("A filter over a filter (AND)", layer, lambda target: spatial(target, 'AND'), EXACT, ['p3', 'p5'])


def text_keys(work, paths):
    """Keys that differ by their case only."""
    # the twin of p6, in the zone, is p7, out of it
    codes = ['ab', 'AB', 'Ab', 'x3', 'x4', 'x5', 'x6', 'X6', 'x8', 'x9', 'y', 'z']
    accents = ['a0', 'a1', 'a2', 'x3', 'x4', 'x5', 'é', 'É', 'x8', 'x9', 'y', 'z']
    for label, driver, extension, values in (
            ('Shapefile, text key that differs by its case', 'ESRI Shapefile', 'shp', codes),
            ('GeoJSON, text key that differs by its case', 'GeoJSON', 'geojson', codes),
            ('GeoJSON, text key that differs by the case of an accented letter', 'GeoJSON', 'geojson', accents),
            ('GeoPackage view, text key that differs by its case', 'GPKG', 'gpkg', codes)):
        path = write_file(os.path.join(work, f'case{len(results)}.{extension}'), driver, {'code_id': values})
        if driver == 'GPKG':  # SQLite compares with the case: the key stands
            path = add_view(path, 'coded', 'geom, code_id, name')
        for said, run in paths.items():
            forget()
            outcome(f"{label}, {said}", QgsVectorLayer(path, 'coded', 'ogr'), run, EXACT)


def accented_keys(work, paths):
    """Text keys with accents in a Shapefile, by the way their encoding is declared."""
    values = ['aé', 'bè', 'cç', 'Zoé', 'été', 'Noël', 'œuf', 'ü', 'x8', 'x9', 'y', 'z']
    source = QgsVectorLayer('Point?crs=EPSG:2154&field=code_id:string&field=name:string', 'accents', 'memory')
    for index, value in enumerate(values):
        feature = QgsFeature(source.fields())
        feature.setAttributes([value, f'p{index}'])
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(700000 + 10 * index, 6600000)))
        source.dataProvider().addFeatures([feature])
    for label, encoding, kept in (('UTF-8', 'UTF-8', True), ('ISO-8859-1', 'ISO-8859-1', True), ('not declared', 'UTF-8', False)):
        path = os.path.join(work, f'accents_{len(results)}.shp')
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName, options.fileEncoding = 'ESRI Shapefile', encoding
        QgsVectorFileWriter.writeAsVectorFormatV3(source, path, QgsProject.instance().transformContext(), options)
        if not kept:
            os.remove(path[:-4] + '.cpg')
        for said, run in paths.items():
            forget()
            layer = QgsVectorLayer(path, 'accents', 'ogr')
            read = [feature['code_id'] for feature in layer.getFeatures()][3:7]
            outcome(f"Shapefile, accents in the key, encoding {label}, key {registered_key(layer)[0]}, reads {read}, {said}",
                    layer, run, EXACT)


def day_keys(work, paths):
    """A date for each feature: no list of dates is written alike by each format."""
    shapefile = write_file(os.path.join(work, 'days.shp'), 'ESRI Shapefile', {'day_id': DAYS})
    package = write_file(os.path.join(work, 'days.gpkg'), 'GPKG', {'day_id': DAYS})
    for label, uri, expected in (('Shapefile', shapefile, EXACT),
                                 ('GeoPackage view', add_view(package, 'days', 'geom, day_id, name'), REFUSED)):
        for said, run in paths.items():
            forget()
            outcome(f"{label}, a date is the only unique field, {said}", QgsVectorLayer(uri, 'days', 'ogr'), run, expected)


def spatialite_without_key(work):
    """A SpatiaLite table without a primary key: its column "fid" is not the number of its features."""
    path = os.path.join(work, 'keyless.sqlite')
    connection = sqlite3.connect(path)
    try:
        connection.enable_load_extension(True)
        connection.load_extension('mod_spatialite')
    except (sqlite3.Error, AttributeError) as exc:
        print(f"INFO  SpatiaLite left out: {exc}", flush=True)
        return
    connection.execute('SELECT InitSpatialMetadata(1)')
    connection.execute('CREATE TABLE points (fid INTEGER, name TEXT)')
    connection.execute("SELECT AddGeometryColumn('points', 'geom', 2154, 'POINT', 'XY')")
    connection.executemany('INSERT INTO points VALUES (?, ?, MakePoint(?, 6600000, 2154))',
                           [(REPEATED[i], f'p{i}', 700000 + 10 * i) for i in range(COUNT)])
    connection.commit()
    connection.close()
    forget()
    layer = QgsVectorLayer(f"dbname='{path}' table=\"points\" (geom)", 'keyless', 'spatialite')
    outcome(f"SpatiaLite table without a key, {len(names(layer))} features", layer, chosen, REFUSED)


def quoted_names(work, paths):
    """A quote in the name of the key."""
    for driver, extension in (('ESRI Shapefile', 'shp'), ('GeoJSON', 'geojson'), ('GPKG', 'gpkg')):
        path = write_file(os.path.join(work, f'quoted.{extension}'), driver,
                          {'num': REPEATED} if driver == 'GPKG' else {'a"b_id': FROM_ONE},
                          options=['FID=a"b_id'] if driver == 'GPKG' else ())
        for said, run in paths.items():
            forget()
            layer = QgsVectorLayer(path, 'quoted', 'ogr')
            outcome(f"{driver}, key {registered_key(layer)[0]}, {said}", layer, run, EXACT)
    from filter_mate.adapters.native_filter.choice import features_matching, key_expression
    layer = QgsVectorLayer('Point?crs=EPSG:2154&field=name:string', 'memory', 'memory')
    layer.dataProvider().addAttributes([QgsField('a"b_id', INTEGER)])
    layer.updateFields()
    for number in FROM_ONE:
        feature = QgsFeature(layer.fields())
        feature.setAttributes([f'p{number - 1}', number])
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(0, 0)))
        layer.dataProvider().addFeatures([feature])
    for single, keys, wanted in ((True, [4], ['p3']), (False, [4, 6], ['p3', 'p5'])):
        expression = key_expression('a"b_id', keys, True, single=single)
        kept = sorted(feature['name'] for feature in features_matching(layer, expression))
        check(f"EXPLORING, a quote in the name of the key, {'one feature' if single else 'several'}", kept == wanted,
              f"{expression} keeps {kept}")


def and_not(work):
    """AND NOT over a filter: only the features it shows are listed, whatever the size of the file."""
    count = 6000
    path = write_file(os.path.join(work, 'long.shp'), 'ESRI Shapefile', {'num': list(range(count))}, count)
    layer = QgsVectorLayer(path, 'long', 'ogr')
    layer.setSubsetString('"num" < 100')
    wide = f'POLYGON((700495 6599995, {700000 + 10 * count} 6599995, {700000 + 10 * count} 6600005, 700495 6600005, ' \
           '700495 6599995))'  # every point from the 50th
    outcome("AND NOT a zone of 5,950 points, over a filter that shows 100", layer,
            lambda target: spatial(target, 'AND NOT', wide), EXACT, [f'p{i}' for i in range(50)])


def unread_features(work):
    """Source features gone when the task reads them: said to the user, not to the log alone."""
    from qgis.PyQt import sip
    from filter_mate.adapters.backends.ogr import filter_executor as files_executor
    from filter_mate.adapters.backends.source_refusal import SourceSelectionError
    from filter_mate.adapters.backends.spatialite import filter_executor as sqlite_executor
    path = write_file(os.path.join(work, 'source.shp'), 'ESRI Shapefile', {'num': REPEATED})
    layer = QgsVectorLayer(path, 'source', 'ogr')

    def read(gone, fids=()):
        """(features read, what is said) of four chosen features, ``gone`` of them deleted; None when refused."""
        features = [feature for feature in layer.getFeatures() if feature['name'] in IN_ZONE]
        for feature in features[:gone]:
            sip.delete(feature)
        task = _Parent(None)
        context = files_executor.OGRSourceContext(
            source_layer=layer, feedback=task, task_parameters={'task': {'features': features, 'feature_fids': list(fids)}})
        try:
            mode, found = files_executor.determine_source_mode(context)
        except SourceSelectionError as refusal:
            return None, [str(refusal)]
        check(f"Files, {gone} gone, ids {list(fids)}: said beside the counts too", task.notes == task.warning_messages, task.notes)
        return (sorted(feature['name'] for feature in found) if mode == 'TASK_PARAMS' else mode), task.warning_messages

    for label, arguments, kept, count in (
            ('every source feature read', (0,), IN_ZONE, 0), ('one source feature gone', (1,), IN_ZONE[1:], 1),
            ('all gone, read again by their ids', (4, [3, 4, 5, 6]), IN_ZONE, 0),
            ('all gone, two found again', (4, [3, 4, 98, 99]), IN_ZONE[:2], 2)):
        try:
            found, said = read(*arguments)
        except Exception as exc:
            traceback.print_exc()
            found, said = f'{type(exc).__name__}: {exc}', []
        right = found == kept and (not said if not count else len(said) == 1 and 'source' in said[0] and str(count) in said[0])
        check(f"Files, {label}", right, f"{found}, says {said}")
    try:
        found, said = read(4)
    except Exception as exc:
        found, said = f'{type(exc).__name__}: {exc}', []
    check("Files, all gone and no id: refused, not the whole layer", found is None and 'source' in said[0], f"{found}, says {said}")

    features = [feature for feature in layer.getFeatures() if feature['name'] in IN_ZONE]
    sip.delete(features[0])
    task = _Parent(None)
    try:
        context = sqlite_executor.SpatialiteSourceContext(source_layer=layer, note_result=task._note_result)
    except TypeError:  # before 2026-12-28: nothing to say it with
        context = sqlite_executor.SpatialiteSourceContext(source_layer=layer)
    found, _again = sqlite_executor.resolve_spatialite_features(
        context, sqlite_executor.SourceMode.TASK_PARAMS, {'task_features': features})
    check("GeoPackage, one source feature gone", len(found) == 3 and len(task.warning_messages) == 1
          and '1' in task.warning_messages[0] and task.notes == task.warning_messages,
          f"{len(found)} read, says {task.warning_messages}, beside the counts {task.notes}")


def main():
    work = tempfile.mkdtemp(prefix='fm_ogr_ids_')
    plugins = os.path.join(work, 'plugins')
    shutil.copytree(REPO, os.path.join(plugins, PACKAGE), ignore=shutil.ignore_patterns(*EXCLUDED))
    sys.path.insert(0, plugins)
    sys.path.append(os.path.join(QgsApplication.pkgDataPath(), 'python', 'plugins'))
    qgis.utils.iface = MagicMock(name='iface')  # its message bar holds what the user is told
    print(f"INFO  QGIS {Qgis.QGIS_VERSION}, GDAL {gdal.__version__}, plugin copied from {REPO}", flush=True)
    plugin_state(work)  # before the tasks are imported: their log is in the folder of the project
    from filter_mate.filtermate_core.domain.raster_filter_criteria import RasterSelection

    zone, raster = zone_layer(), QgsRasterLayer(write_raster(os.path.join(work, 'zone.tif')), 'raster', 'gdal')
    QgsProject.instance().addMapLayers([zone, raster], False)
    paths = {
        'spatial filter': spatial,
        'features chosen': chosen,
        'cross filter': crossed(zone),
        'cross filter from a raster': crossed(raster, raster_selection=RasterSelection(minimum=1), filter_source=False),
    }
    for scenario in (lambda: files(work, paths), lambda: geopackages(work, paths), lambda: renumbered_views(work, paths),
                     lambda: through_the_engine(work), lambda: edited(work), lambda: kept_keys(work),
                     lambda: read_through_a_filter(work, paths), lambda: text_keys(work, paths),
                     lambda: accented_keys(work, paths), lambda: day_keys(work, paths),
                     lambda: spatialite_without_key(work),
                     lambda: quoted_names(work, paths), lambda: and_not(work), lambda: unread_features(work)):
        try:
            scenario()
        except Exception as exc:
            traceback.print_exc()
            check(f"raised {type(exc).__name__}: {exc}", False)

    failed = results.count('FAIL')
    print(f"\n{results.count('PASS')} passed, {failed} failed (QGIS {Qgis.QGIS_VERSION})", flush=True)
    shutil.rmtree(work, ignore_errors=True)
    sys.stdout.flush()
    os._exit(1 if failed else 0)  # skip the QGIS teardown, it may crash on exit


if __name__ == '__main__':
    main()
