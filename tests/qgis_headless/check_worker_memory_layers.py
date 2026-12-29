# -*- coding: utf-8 -*-
"""
No worker reads a memory layer of the project, nor its provider, in a real QGIS (2026-12-28).

The main thread writes in the features of a memory layer as its edits are saved: a worker that read them in the same place
missed some, or read them half written. Each case below runs a task of the plugin as the dock does (a filter, an export,
Unfilter, Reset, a cross filter, the registration of the layers, a read of the dock) and counts, while it runs:

- the calls its worker makes in Python to a memory layer of the project, or to its provider;
- the readings QGIS makes by itself of the layer ``look`` in the worker: an expression that looks into it, the query of a
  virtual layer, a join. ``look`` has a calculated field, ``fm_here("num")``: a function in Python, that QGIS calls in the
  thread where it reads the layer, whatever its version;
- in a debug version of QGIS (``latest``), its messages « is run from a different thread than the object lives in ».

All must be 0, and the result of the task the one written here.

A: a task for which nothing was taken when it was created. B1: a layer being edited; B2: calculated and joined fields;
B3: features selected in the layer; B4: an expression, or a subset, that looks into a memory layer; B5: a spatial index.
C: the exports, and the other tasks.

    docker run --rm -v "$PWD:/src:ro" qgis/qgis:ltr python3 /src/tests/qgis_headless/check_worker_memory_layers.py

Prints one ``PASS`` / ``FAIL`` line per check and ``N passed, M failed``; exits with 1 when one fails. ``FM_REPO`` copies
another checkout of the plugin (to see the same checks before a change). ``FM_CALLS=1`` lists the calls.
"""
import collections
import faulthandler
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import traceback
from types import SimpleNamespace
from unittest.mock import MagicMock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_ogr_feature_ids as base  # noqa: E402  (makes the QgsApplication)
from check_ogr_feature_ids import app, check, names, results  # noqa: E402
from osgeo import ogr  # noqa: E402
from qgis.core import (  # noqa: E402
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsExpression, QgsExpressionFunction, QgsFeature, QgsFeatureRequest,
    QgsField, QgsGeometry, QgsMapLayer, QgsProject, QgsRelation, QgsVectorDataProvider, QgsVectorLayer,
    QgsVectorLayerJoinInfo,
)
from qgis.PyQt.QtCore import qInstallMessageHandler  # noqa: E402
import qgis.utils  # noqa: E402

faulthandler.enable()
MAIN = threading.get_ident()
MARK = 'memory layer '  # the object name of the layers and providers watched, that QGIS writes in its messages
watched, seen, KEPT = {}, collections.Counter(), []
project = QgsProject.instance()
LOOK = "aggregate('look', 'max', \"seen\")"  # 2: look has three features, but for the cases that say so


# --- who reads ---------------------------------------------------------------------

def _count(what):
    if watched and threading.get_ident() != MAIN:
        seen[what] += 1


def _noted(name, original):
    def call(self, *args, **kwargs):
        if threading.get_ident() != MAIN and watched:
            try:
                if id(self) in watched or self.objectName().startswith(MARK):
                    _count(f'{type(self).__name__}.{name}()')
            except RuntimeError:  # deleted
                pass
        return original.__get__(self, type(self))(*args, **kwargs)  # an unbound one is that of the base class
    call.noted = True
    return call


for _class in (QgsMapLayer, QgsVectorLayer, QgsVectorDataProvider):
    for _name in ('clone', 'crs', 'customProperty', 'dataProvider', 'dataSourceUri', 'displayExpression', 'editBuffer',
                  'expressionField', 'extent', 'featureCount', 'featureSource', 'fields', 'geometryType', 'getFeature',
                  'getFeatures', 'getSelectedFeatures', 'handlePostCloneOperations', 'hasFeatures', 'hasSpatialIndex', 'id',
                  'isEditable', 'isModified', 'isSpatial', 'isValid', 'maximumValue', 'metadata', 'minimumValue', 'name',
                  'primaryKeyAttributes', 'providerType', 'publicSource', 'selectedFeatureCount', 'selectedFeatureIds',
                  'selectedFeatures', 'setSubsetString', 'source', 'sourceCrs', 'storageType', 'subsetString', 'uniqueValues',
                  'vectorJoins', 'wkbType'):
        _found = next((vars(cls)[_name] for cls in _class.__mro__ if _name in vars(cls)), None)
        if _found is not None and hasattr(_found, '__get__') and not hasattr(_found, 'noted'):
            setattr(_class, _name, _noted(_name, _found))


def _message(_kind, _context, text):
    if 'is run from a different thread' in text and MARK in text:
        _count('a message of QGIS')


qInstallMessageHandler(_message)


class Here(QgsExpressionFunction):
    """``fm_here(value)``: the value, and where QGIS evaluates it."""

    def __init__(self):
        super().__init__('fm_here', 1, 'bench', '')

    def func(self, values, _context, _parent, _node):
        _count('look, read by QGIS')
        return values[0]


HERE = Here()
QgsExpression.registerFunction(HERE)


# --- layers ------------------------------------------------------------------------

def memory(name, wkts, kind='Point', fields='field=num:integer&field=name:string'):
    layer = QgsVectorLayer(f'{kind}?crs=EPSG:2154&{fields}', name, 'memory')
    rows = []
    for index, wkt in enumerate(wkts):
        row = QgsFeature(layer.fields())
        row.setAttributes([index, f'p{index}'])
        row.setGeometry(QgsGeometry.fromWkt(wkt))
        rows.append(row)
    assert layer.dataProvider().addFeatures(rows)[0]
    layer.updateExtents()
    return added(layer)


def added(layer):
    """``layer`` in the project, watched when it is a memory layer."""
    project.addMapLayer(layer, False)
    if layer.providerType() == 'memory':
        layer.setObjectName(MARK + layer.name()), layer.dataProvider().setObjectName(MARK + layer.name())
        KEPT.append(layer.dataProvider())
    return layer


def points(name='tgt', count=12, **more):
    return memory(name, [f'POINT({700000 + 10 * i} 6600000)' for i in range(count)], **more)


def zones(name='src'):
    """Six polygons, zone n around the points 2n and 2n + 1."""
    return memory(name, ['POLYGON(({0} 6599996, {1} 6599996, {1} 6600004, {0} 6600004, {0} 6599996))'.format(
        699996 + 20 * i, 700014 + 20 * i) for i in range(6)], kind='Polygon')


def look(count=3):
    layer = points('look', count)
    layer.addExpressionField('fm_here("num")', QgsField('seen', base.INTEGER))
    return layer


def joined(layer, other):
    join = QgsVectorLayerJoinInfo()
    join.setJoinLayer(other), join.setJoinFieldName('num'), join.setTargetFieldName('num')
    # QGIS 4.3 and 4.4 crash alone on two features joined, without the cache, to a layer that has a calculated field
    join.setPrefix('j_'), join.setUsingMemoryCache(Qgis.versionInt() >= 40300)
    layer.addJoin(join)


def p(*numbers):
    return sorted(f'p{number}' for number in numbers)


# --- tasks -------------------------------------------------------------------------

def pump(done, seconds=60):
    limit = time.time() + seconds
    while not done() and time.time() < limit:
        app.processEvents()
        time.sleep(0.005)
    return done()


def run(task):
    """``task`` through the task manager, to the end of its finished(). Returns its result."""
    ended, original = [], task.finished

    def finished(result):  # None: sip wants nothing else of a void method
        try:
            original(result)
        finally:
            ended.append(result)
    task.finished = finished
    QgsApplication.taskManager().addTask(task)
    pump(lambda: ended)
    return bool(ended and ended[0])


def engine(source, target, expression, features=(), action='filter', before=None, **settings):
    """The filter of the dock on ``source`` and ``target``."""
    from filter_mate.adapters.native_filter.choice import ChoiceReading
    from filter_mate.adapters.native_filter.parameters import native_filter_parameters
    from filter_mate.core.tasks.filter_task import FilterEngineTask
    settings = {'has_layers_to_filter': True, 'layers_to_filter': [target.id()], 'has_geometric_predicates': True,
                'geometric_predicates': ['Intersect'], 'has_buffer_value': False, 'buffer_value': 0.0,
                'has_combine_operator': False, **settings}
    known = base.entries(source, target)
    task = FilterEngineTask(action, action, native_filter_parameters(
        source, ChoiceReading(features=list(features), expression=expression), settings, project_layers=known, project=project,
        **base.STATE))
    if before is not None:
        before(task)
    return run(task)


AND = {'has_combine_operator': True, 'source_layer_combine_operator': 'AND', 'other_layers_combine_operator': 'AND'}


def case(label, function, expected, watch=None):
    """``function()`` gives ``(what it does, what is read after it)``: the first is run and counted."""
    try:
        act, read = function()
        watched.update((id(layer), layer) for layer in project.mapLayers().values() if layer.providerType() == 'memory')
        watched.setdefault('any', None)
        try:
            outcome = act()
        finally:
            found = dict(seen)
            watched.clear(), seen.clear()
        total = sum(found.values())
        check(f'{label}: no memory layer is read in the worker', not total,
              '' if not total else f'{total} times' + (f' {found}' if os.environ.get('FM_CALLS') else ''))
        got = read(outcome)
        check(f'{label}: the result', got == expected, '' if got == expected else f'{got} instead of {expected}')
    except Exception as exc:
        watched.clear(), seen.clear()
        traceback.print_exc()
        check(f'{label}: raised {type(exc).__name__}: {exc}', False)
    for layer in project.mapLayers().values():
        if layer.type() == QgsMapLayer.LayerType.VectorLayer and layer.isEditable():
            layer.rollBack()
    project.relationManager().clear()
    project.removeAllMapLayers()


# --- filters -----------------------------------------------------------------------

def filters(work):
    def of(prepare=None, expression='"num" < 3', features=None, source=None, target=None, before=None, **settings):
        """What a filter leaves of the target; ``prepare(source, target)`` first."""
        def function():
            src, tgt = source() if source else zones(), target() if target else points()
            more = prepare(src, tgt) if prepare else None
            KEPT.append(more)
            chosen = [feature for feature in src.getFeatures() if feature['num'] in features] if features else ()
            return lambda: engine(src, tgt, expression, chosen, before=before, **settings), lambda done: done and names(tgt)
        return function

    first = p(0, 1, 2, 3, 4, 5)
    case('a filter by an expression', of(), first)
    case('a filter by features chosen', of(features=[0, 2], expression='"num" IN (0, 2)'), p(0, 1, 4, 5))
    case('a filter with a distance', of(expression='"num" = 1', has_buffer_value=True, buffer_value=8.0), p(1, 2, 3, 4))

    def both(src, tgt):
        src.setSubsetString('"num" < 5'), tgt.setSubsetString('"num" < 3')
    # An expression alone, and a source already filtered: the plugin takes the targets by all that the source showed
    shown = p(*range(10))
    case('layers filtered already, replaced', of(both), shown)
    case('layers filtered already, refined', of(both, **AND), p(0, 1, 2))

    def forget(task):
        task._layer_facts.release()
        task._layer_facts = None
    case('A, nothing taken for the task', of(both, before=forget), shown)

    def edited(src, _tgt):  # QGIS filters no layer being edited: the source stays whole, the target is filtered
        src.startEditing()
        assert src.deleteFeatures([next(f.id() for f in src.getFeatures() if f['num'] == 0)])
    case('B1, the source is being edited', of(edited, expression='"num" < 2'), p(2, 3))

    # The dock sends the features of an expression with it: a memory layer does not read such a field in its filter
    for label, prepare, expression in (
            ('a calculated field', lambda src, _tgt: src.addExpressionField(
                '"num" * 2', QgsField('twice', base.INTEGER)), '"twice" < 6'),
            ('a field that looks into a layer', lambda src, _tgt: (look(), src.addExpressionField(
                LOOK, QgsField('most', base.INTEGER))), '"num" <= "most"'),
            ('a joined field', lambda src, _tgt: joined(src, look()), '"j_seen" >= 0')):
        case(f'B2, {label}', of(prepare), first)
        case(f'B2, {label}, filtered by it', of(prepare, expression=expression, features=[0, 1, 2]), first)
    case('B3, features selected in the layer', of(lambda src, _tgt: src.selectByIds([1, 2])), p(0, 1, 2, 3))  # they come first
    case('B4, an expression that looks into a layer', of(lambda _src, _tgt: look(), expression=f'"num" <= {LOOK}'), first)
    case('B4, a distance that looks into a layer', of(
        lambda _src, _tgt: look(), expression='"num" = 1', has_buffer_value=True, buffer_value=0.0, buffer_value_property=True,
        buffer_value_expression=f'4 * {LOOK}'), p(1, 2, 3, 4))

    def subsets(src, tgt):
        look()
        assert src.setSubsetString(f'"num" < {LOOK}') and tgt.setSubsetString(f'"num" < 1 + {LOOK}')
    case('B4, subsets that look into a layer', of(subsets, expression='"num" < 5', **AND), p(0, 1, 2))
    case('B5, a spatial index', of(lambda src, tgt: (
        src.dataProvider().createSpatialIndex(), tgt.dataProvider().createSpatialIndex())), first)

    def file():
        path = base.write_file(os.path.join(work, f'{len(KEPT)}.gpkg'), 'GPKG', {'num': list(range(12))})
        KEPT.append(path)
        return added(QgsVectorLayer(path + '|layername=points', 'file', 'ogr'))
    case('a file filtered by a memory layer', of(target=file), first)
    case('B2, a file joined to a memory layer', of(
        lambda src, _tgt: joined(src, look()), source=file, expression='"j_seen" >= 0'), p(0, 1, 2))
    case('B4, a file whose expression looks into a memory layer', of(
        lambda _src, _tgt: look(), source=file, expression=f'"num" <= {LOOK}'), p(0, 1, 2))
    case('B4, a file with a field that looks into a memory layer', of(
        lambda src, _tgt: (look(), src.addExpressionField(LOOK, QgsField('most', base.INTEGER))), source=file,
        expression='"num" <= "most"'), p(0, 1, 2))

    def undone(action):
        def function():
            src, tgt = zones(), points()
            assert engine(src, tgt, '"num" < 3') and names(tgt) == first
            return lambda: engine(src, tgt, '"num" < 3', action=action), lambda done: done and (len(names(src)), len(names(tgt)))
        return function
    case('C, Unfilter', undone('unfilter'), (6, 12))
    case('C, Reset', undone('reset'), (6, 12))


# --- exports -----------------------------------------------------------------------

def written(path, table=None):
    """``{field: values}`` of a file, in the order of ``num``."""
    source = ogr.Open(path)
    layer = source.GetLayerByName(table) if table else source.GetLayer(0)
    definition = layer.GetLayerDefn()
    fields = [definition.GetFieldDefn(index).GetName() for index in range(definition.GetFieldCount())]
    rows = sorted(([row.GetField(name) for name in fields] for row in layer), key=lambda row: row[fields.index('num')])
    return {name: [row[index] for row in rows] for index, name in enumerate(fields)}


def exports(work):
    from processing.core.Processing import Processing
    Processing.initialize()
    if QgsApplication.processingRegistry().algorithmById('native:package') is None:  # before QGIS 3.36
        from qgis.analysis import QgsNativeAlgorithms
        QgsApplication.processingRegistry().addProvider(QgsNativeAlgorithms(QgsApplication.processingRegistry()))
    from filter_mate.core.tasks.filter_task import FilterEngineTask

    def layers():
        """``plain``: filtered, and being edited. ``rich``: a joined field, a calculated one, and a relation."""
        plain, rich, other = points('plain'), points('rich', 5), look()
        joined(rich, other)
        rich.addExpressionField('"num" * 2', QgsField('twice', base.INTEGER))
        rich.setFieldAlias(0, 'A number')
        assert plain.setSubsetString('"num" < 3')
        plain.startEditing()
        assert plain.changeAttributeValue(next(plain.getFeatures()).id(), 1, 'edited')
        relation = QgsRelation()
        relation.setId('rel'), relation.setName('rel'), relation.setReferencingLayer(rich.id())
        relation.setReferencedLayer(other.id()), relation.addFieldPair('num', 'num')
        project.relationManager().addRelation(relation)
        assert relation.isValid()
        return plain, rich

    def export(chosen, folder, file=None, crs=None, stream=False, byname=False, **options):
        known = base.entries(*chosen)
        settings = {'HAS_LAYERS_TO_EXPORT': True, 'HAS_DATATYPE_TO_EXPORT': True, 'HAS_STYLES_TO_EXPORT': True,
                    'STYLES_TO_EXPORT': 'QML', 'HAS_OUTPUT_FOLDER_TO_EXPORT': True,
                    'OUTPUT_FOLDER_TO_EXPORT': os.path.join(folder, file) if file else folder,
                    'HAS_PROJECTION_TO_EXPORT': bool(crs), 'PROJECTION_TO_EXPORT': crs, **options}
        wanted = [{'layer_name': layer.name()} if byname else known[layer.id()]['infos'] for layer in chosen]
        streaming = {'enabled': {'value': stream}, 'feature_threshold': {'value': 2}, 'chunk_size': {'value': 2}}
        return FilterEngineTask('export', 'export', {'infos': dict(known[chosen[0].id()]['infos']), 'task': {
            'layers': wanted, 'EXPORTING': settings, 'config_data': {'APP': {'OPTIONS': {'STREAMING_EXPORT': streaming}}}}})

    data = {'plain': {'num': [0, 1, 2], 'name': ['edited', 'p1', 'p2']},
            'rich': {'num': [0, 1, 2, 3, 4], 'name': [f'p{i}' for i in range(5)], 'j_name': ['p0', 'p1', 'p2', None, None],
                     'j_seen': [0, 1, 2, None, None], 'twice': [0, 2, 4, 6, 8]}}
    sidecar = {'relation': True, 'calculated': True, 'alias': True}

    def style(text):
        return {'relation': 'id="rel"' in text, 'calculated': '&quot;num&quot; * 2' in text, 'alias': 'A number' in text}

    def of(find, **options):
        """The data and the styles in the files, ``find(folder, name)`` gives the path, the table and the style of one."""
        def function():
            folder = tempfile.mkdtemp(dir=work)
            task = export(layers(), folder, **options)

            def read(done):
                found = {name: find(folder, name) for name in data}
                return (done, {name: written(path, table) for name, (path, table, _style) in found.items()},
                        style(found['rich'][2]()))
            return lambda: run(task), read
        return function

    def text_of(path):
        def read():
            with open(path, encoding='utf-8') as file:
                return file.read()
        return read

    def in_a_file(extension):
        return lambda folder, name: (os.path.join(folder, name + extension), None, text_of(os.path.join(folder, name + '.qml')))

    def in_a_package(folder, name):
        path = os.path.join(folder, 'out.gpkg')

        def read():
            connection = sqlite3.connect(path)
            try:
                return connection.execute('SELECT styleQML FROM layer_styles WHERE f_table_name = ?', (name,)).fetchone()[0]
            finally:
                connection.close()
        return path, name, read

    case('C, an export to GeoJSON', of(in_a_file('.geojson'), DATATYPE_TO_EXPORT='GeoJSON'), (True, data, sidecar))
    case('C, an export of layers given by their name', of(
        in_a_file('.geojson'), DATATYPE_TO_EXPORT='GeoJSON', byname=True), (True, data, sidecar))
    case('C, an export in pieces', of(
        in_a_file('.geojson'), DATATYPE_TO_EXPORT='GeoJSON', stream=True), (True, data, sidecar))
    case('C, an export by lots', of(
        in_a_file('.geojson'), DATATYPE_TO_EXPORT='GeoJSON', BATCH_OUTPUT_FOLDER=True), (True, data, sidecar))
    # native:package writes the style of a copy it makes, as it always did: it never knew the relations. The calculated
    # field is a column of the file, as in every format; QGIS reads the column, whatever the style says of it.
    case('C, an export to GeoPackage', of(in_a_package, DATATYPE_TO_EXPORT='GPKG', file='out.gpkg'),
         (True, data, {'relation': False, 'calculated': False, 'alias': True}))
    case('C, an export to GeoPackage in another CRS', of(
        in_a_package, DATATYPE_TO_EXPORT='GPKG', file='out.gpkg', crs=QgsCoordinateReferenceSystem('EPSG:4326').toWkt()),
        (True, data, sidecar))

    def refused(**options):
        def function():
            folder, layer = tempfile.mkdtemp(dir=work), points('strict', fields='field=num:integer&field=name:string(4)')
            layer.startEditing()
            assert layer.changeAttributeValue(next(f.id() for f in layer.getFeatures() if f['num'] == 2), 1, 'too long for it')
            task = export([layer], folder, **options)
            return lambda: run(task), lambda done: (
                done, 'exceeds maximum field length' in f'{task.message} {task.exception}',
                [name for _path, _folders, files in os.walk(folder) for name in files])
        return function
    for datatype, file in (('GeoJSON', 'out.geojson'), ('GPKG', 'out.gpkg')):
        case(f'C, a value not saved that its field refuses is said, {datatype}',
             refused(DATATYPE_TO_EXPORT=datatype, file=file), (False, True, []))


# --- the other tasks ---------------------------------------------------------------

def other_tasks():
    from filter_mate.adapters.modules import facets
    from filter_mate.adapters.public_api import operations
    from filter_mate.adapters.qgis import async_query, navigation
    from filter_mate.core.tasks.expression_evaluation_task import ExpressionEvaluationTask
    from filter_mate.core.tasks.layer_management_task import LayersManagementEngineTask
    from filter_mate.ui.controllers import target_counts
    from filter_mate.ui.widgets.custom_widgets import QgsCheckableComboBoxFeaturesListPickerWidget
    from qgis.gui import QgsMapCanvas

    def virtual():
        look(6)
        layer = QgsVectorLayer('?query=SELECT num, name, seen, geometry FROM look&geometry=geometry:1:2154&uid=num', 'virt',
                               'virtual')
        assert layer.isValid()
        return added(layer)

    def subset():
        look(6)
        layer = points('sub')
        assert layer.setSubsetString(f'"num" <= {LOOK}')
        return layer

    def field():
        look(6)
        layer = points('calc', 6)
        layer.addExpressionField(LOOK, QgsField('most', base.INTEGER))
        return layer

    def said(make):
        """The same, what its rows say being a calculated field: QGIS 4.4 crashes when it is read twice from one source."""
        def made():
            layer = make()
            layer.addExpressionField('"name"', QgsField('said', layer.fields().at(layer.fields().lookupField('name')).type()))
            return layer
        return made

    kinds = {'a virtual layer': virtual, 'a subset that looks into a layer': subset}
    six = p(0, 1, 2, 3, 4, 5)

    def query(layer, compute):
        """``compute`` in a read of the dock; its result."""
        owner, got = SimpleNamespace(), {}
        task = async_query.submit_query(owner, 'slot', layer, 'bench', compute, lambda result: got.update(result=result))
        pump(lambda: task.deliver is None)
        return got.get('result', repr(task.error))

    def dock(make):
        def function():
            layer = make()
            return lambda: query(layer, lambda task: sorted(f['name'] for f in task.features(QgsFeatureRequest()))), lambda got: got
        return function

    def zoom(make):
        def function():
            layer, canvas, extents = make(), QgsMapCanvas(), []
            KEPT.append(canvas)  # its reads belong to it
            canvas.setDestinationCrs(layer.crs())

            def act():
                kept = navigation.navigate_extent
                navigation.navigate_extent = lambda _canvas, extent, **_more: extents.append((extent.xMinimum(), extent.xMaximum()))
                try:
                    task = async_query.queue_union_zoom([layer], canvas)
                    pump(lambda: task.deliver is None)
                finally:
                    navigation.navigate_extent = kept
            return act, lambda _done: extents
        return function

    def custom(make):
        def function():
            layer = make()
            task = ExpressionEvaluationTask('bench', layer, '"num" >= 1')
            return lambda: run(task), lambda done: done and sorted(f['name'] for f in task.result_features)
        return function

    def cross(make, **options):
        def function():
            layer, zone = make(), zones('zone')
            return (lambda: operations.cross_filter(zone, [layer], selected_only=False, **options),
                    lambda got: (len(got.done), names(layer)))
        return function

    def registration(make):
        def function():
            layer = make()
            task = LayersManagementEngineTask('registration', 'add_layers', {'task': {
                'layers': [layer], 'config_data': base.STATE['config_data'], 'db_file_path': base.STATE['db_file_path'],
                'project_uuid': base.STATE['project_uuid'], 'project_layers': {}, 'reset_all_layers_variables_flag': False}})
            return lambda: run(task), lambda done: (done, list(task.project_layers) == [layer.id()])
        return function

    def numbers(make):
        """Those beside the layers to filter."""
        def function():
            layer, zone, bare = make(), zones('zone'), {}
            counts = target_counts.TargetCounts
            controller = SimpleNamespace(_dock=SimpleNamespace(), _bare=bare)
            setattr(controller._dock, target_counts.TARGETS, SimpleNamespace(centroid_layer_ids=lambda: []))
            controller._unfiltered = lambda one: counts._unfiltered(controller, one)
            relation = target_counts.reads.Relation(('Intersect',))
            shapes = [f.geometry() for f in zone.getFeatures() if f['num'] < 2]

            def act():
                snapshots, place = counts._snapshots(controller, zone, [layer], relation)
                return query(zone, lambda task: target_counts.reads.match_all(
                    task, shapes, snapshots, relation, place(shapes, False)[0]))
            return act, lambda got: got[layer.id()].count
        return function

    def panel(make):
        """The values a panel reads of a long layer."""
        def function():
            layer = make()

            def act():
                copy = facets._copy_of(layer, layer.subsetString())
                return query(layer, facets._in_task(facets._planned(copy, [(False, 'name')], 100, None), layer, copy))
            return act, lambda got: sorted(got[0][(False, 'name')].values())
        return function

    def ticks(make, field='name'):
        """« Several » of EXPLORING ticks what is selected on the map: read by a task, then at once, as when Filter is
        clicked meanwhile, before the task read it and once it did: from the same source then."""
        def function():
            layer = make()
            picker = QgsCheckableComboBoxFeaturesListPickerWidget({})
            KEPT.append(picker)  # its reads belong to it
            picker.setLayer(layer, {'infos': {'primary_key_name': 'num', 'primary_key_is_numeric': True},
                                    'exploring': {'multiple_selection_expression': field}})
            pump(lambda: not picker.awaitsRows(), 5)
            layer.selectAll()

            def act():
                told = []
                picker.tickSelected(told.append)
                pump(lambda: told)
                picker.tickSelected(told.append)
                picker.bringRows()
                picker.tickSelected(told.append)
                picker._lookup_query.task.deliver = lambda _read: picker.bringRows()
                pump(lambda: len(told) > 2)
                return told
            return act, lambda told: [sorted(keys) for keys in told]
        return function

    for kind, make in kinds.items():
        case(f'C, the features selected, ticked in a list, {kind}', ticks(make), [[0, 1, 2, 3, 4, 5]] * 3)
        case(f'C, the features selected, ticked in a list by a calculated field, {kind}', ticks(said(make), 'said'),
             [[0, 1, 2, 3, 4, 5]] * 3)
        case(f'C, a read of the dock, {kind}', dock(make), six)
        case(f'C, the zoom on the layers filtered, {kind}', zoom(make), [(699975.0, 700075.0)])  # with a margin
        case(f'C, a custom selection, {kind}', custom(make), p(1, 2, 3, 4, 5))
        case(f'C, a cross filter, {kind}', cross(make), (1, six if make is virtual else base.EVERY))
        case(f'C, a cross filter that refines, {kind}', cross(make, operator='AND'), (1, six))
        case(f'C, the registration, {kind}', registration(make), (True, True))
        case(f'C, the numbers of the layers to filter, {kind}', numbers(make), 4)
        case(f'C, the values of a panel, {kind}', panel(make), six)
    case('C, a custom selection, a field that looks into a layer', custom(field), p(1, 2, 3, 4, 5))
    case('C, the registration, a field that looks into a layer', registration(field), (True, True))


def main():
    work = tempfile.mkdtemp(prefix='fm_worker_memory_')
    plugins = os.path.join(work, 'plugins')
    shutil.copytree(base.REPO, os.path.join(plugins, base.PACKAGE), ignore=shutil.ignore_patterns(*base.EXCLUDED))
    sys.path.insert(0, plugins)
    sys.path.append(os.path.join(QgsApplication.pkgDataPath(), 'python', 'plugins'))
    qgis.utils.iface = MagicMock(name='iface')
    print(f"INFO  QGIS {Qgis.QGIS_VERSION}, plugin copied from {base.REPO}", flush=True)
    base.plugin_state(work)
    for scenario in (lambda: filters(work), lambda: exports(work), other_tasks):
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
