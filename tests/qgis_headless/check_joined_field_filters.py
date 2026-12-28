# -*- coding: utf-8 -*-
"""
A filter on a joined or a virtual field keeps the right features, in a real QGIS.

2026-12-28: on a GeoPackage, Filter of a list of values on a joined or a virtual field wrote ``"owners_owner" IN ('Ann')``
in the filter of the layer. The database knows no such column (SQLite reads the unknown name in double quotes as a text):
no feature was left, and nothing said why. Each widget of a panel that filters, FILTERING and EXPLORING are run on such a
field, on a GeoPackage, a Shapefile, a SpatiaLite, a memory and a delimited text layer. A filter keeps the features of the choice (and no
other), or is refused with a message and the layer keeps showing what it showed: never a layer emptied without a word.

    docker run --rm -v "$PWD:/src:ro" qgis/qgis:ltr python3 /src/tests/qgis_headless/check_joined_field_filters.py

Prints one ``PASS`` / ``FAIL`` line per check and ``N passed, M failed``; exits with 1 when one fails.
"""
import os
import shutil
import sys
import tempfile
import traceback
from unittest.mock import MagicMock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_ogr_feature_ids as base  # noqa: E402  (its QgsApplication and its helpers of the engine)

from qgis.PyQt.QtCore import QDate  # noqa: E402
from qgis.core import (  # noqa: E402
    Qgis, QgsApplication, QgsDataSourceUri, QgsFeature, QgsField, QgsGeometry, QgsPointXY, QgsProject,
    QgsVectorFileWriter, QgsVectorLayer, QgsVectorLayerJoinInfo,
)
import qgis.utils  # noqa: E402

COUNT = 20
EVERY = sorted(f'p{i:02d}' for i in range(COUNT))
ODD = [name for name in EVERY if int(name[1:]) % 2]  # code a: owner Ann, score 5, seen in January
EVEN = [name for name in EVERY if not int(name[1:]) % 2]
FIRST_SIX = EVERY[:6]  # twice (num * 2) <= 10
STORES = ('GeoPackage', 'Shapefile', 'SpatiaLite', 'memory', 'CSV')
project = QgsProject.instance()
check = base.check


def memory(uri, name, rows):
    layer = QgsVectorLayer(uri, name, 'memory')
    features = []
    for geometry, attributes in rows:
        feature = QgsFeature(layer.fields())
        if geometry is not None:
            feature.setGeometry(geometry)
        feature.setAttributes(list(attributes))
        features.append(feature)
    layer.dataProvider().addFeatures(features)
    layer.updateExtents()
    return layer


def point(i):
    return QgsGeometry.fromPointXY(QgsPointXY(700000 + 10 * i, 6600000))


def plots_source(name):
    return memory('Point?crs=EPSG:2154&field=name:string&field=code:string&field=num:integer', name,
                  [(point(i), (f'p{i:02d}', 'a' if i % 2 else 'b', i)) for i in range(COUNT)])


def stored(work, store, number):
    """The layer of 20 plots in ``store``, with a join on its code and three virtual fields."""
    name = f'plots{number}'
    source = plots_source(name)
    if store == 'memory':
        layer = source
    elif store == 'CSV':
        path = os.path.join(work, f'{name}.csv')
        with open(path, 'w', encoding='utf-8') as file:
            file.write('name,code,num,x,y\n' + ''.join(
                f'p{i:02d},{"a" if i % 2 else "b"},{i},{700000 + 10 * i},6600000\n' for i in range(COUNT)))
        layer = QgsVectorLayer(f'file://{path}?delimiter=,&xField=x&yField=y&crs=EPSG:2154', name, 'delimitedtext')
    else:
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.layerName = name
        driver, extension = {'GeoPackage': ('GPKG', 'gpkg'), 'Shapefile': ('ESRI Shapefile', 'shp'),
                             'SpatiaLite': ('SQLite', 'sqlite')}[store]
        options.driverName = driver
        if store == 'SpatiaLite':
            options.datasourceOptions = ['SPATIALITE=YES']
        path = os.path.join(work, f'{name}.{extension}')
        written = QgsVectorFileWriter.writeAsVectorFormatV3(source, path, project.transformContext(), options)
        assert written[0] == QgsVectorFileWriter.WriterError.NoError, written
        if store == 'SpatiaLite':
            uri = QgsDataSourceUri()
            uri.setDatabase(path)
            uri.setDataSource('', name, 'geometry')
            layer = QgsVectorLayer(uri.uri(), name, 'spatialite')
        else:
            layer = QgsVectorLayer(path if store == 'Shapefile' else f'{path}|layername={name}', name, 'ogr')
    assert layer.isValid() and layer.featureCount() == COUNT, (store, layer.featureCount())
    owners = memory('None?field=code:string&field=owner:string&field=score:integer&field=seen:date', f'owners{number}',
                    [(None, ('a', 'Ann', 5, QDate(2026, 1, 5))), (None, ('b', 'Bob', 9, QDate(2026, 3, 5)))])
    assert owners.featureCount() == 2
    project.addMapLayer(layer)
    project.addMapLayer(owners)
    join = QgsVectorLayerJoinInfo()
    join.setJoinLayer(owners)
    join.setJoinFieldName('code')
    join.setTargetFieldName('code')
    join.setPrefix('owners_')
    join.setUsingMemoryCache(True)
    layer.addJoin(join)
    try:
        from qgis.PyQt.QtCore import QMetaType
        text, integer, day = QMetaType.Type.QString, QMetaType.Type.Int, QMetaType.Type.QDate
        QgsField('probe', day)
    except (AttributeError, TypeError):
        from qgis.PyQt.QtCore import QVariant
        text, integer, day = QVariant.String, QVariant.Int, QVariant.Date
    layer.addExpressionField('upper("code")', QgsField('upper_code', text))
    layer.addExpressionField('"num" * 2', QgsField('twice', integer))
    layer.addExpressionField('make_date(2026, if("num" % 2 = 1, 1, 3), 5)', QgsField('virtual_day', day))
    return layer, owners


def names(layer):
    return sorted(feature['name'] for feature in layer.getFeatures())


def told(report):
    if report is None:
        return ''
    return ' | '.join(filter(None, [report.error] + [f'{key}: {value}' for key, value in report.skipped.items()]))


def judge(label, layer, expected, said):
    """PASS: the features of the choice; or a refusal said, the layer as it was. The kept features are printed."""
    kept, subset = names(layer), layer.subsetString()
    right = kept == expected and not said
    refused = bool(said) and kept == EVERY
    print(f"INFO  {label}: keeps {len(kept)} of {COUNT} (wanted {len(expected)}), filter {subset[:110]!r}"
          + (f", said {said[:200]!r}" if said else ''), flush=True)
    check(f"{label}: {'the features of the choice' if not said else 'refused, nothing filtered'}", right or refused,
          '' if right or refused else f"keeps {kept[:8]} ({len(kept)}) by {subset[:120]!r}")


def widgets(joined):
    """(label, kind, field, options of make, what the user chose, expected names) for a joined or a virtual field."""
    owner, value = ('owners_owner', 'Ann') if joined else ('upper_code', 'A')
    number = ('owners_score', 5, 6, ODD) if joined else ('twice', 0, 10, FIRST_SIX)
    day = 'owners_seen' if joined else 'virtual_day'
    return [
        ('values', 'values', owner, dict(values=[value, 'zz']), dict(chosen=[value]), ODD),
        ('pick one', 'pick', owner, dict(key=owner), dict(chosen=[value]), ODD),
        ('pick several', 'pick', owner, dict(key=owner, mode='several'), dict(chosen=[value]), ODD),
        ('pick expression', 'pick', owner, dict(key=owner), dict(mode='expression', expression=f'"{owner}" = \'{value}\''),
         ODD),
        ('range', 'range', number[0], dict(minimum=0, maximum=40, integer=True), dict(low=number[1], high=number[2]),
         number[3]),
        ('period', 'period', day, dict(), dict(low='2026-01-01', high='2026-01-31'), ODD),
    ]


def panel_pass(layer, kind, field, options, choice, known):
    from filter_mate.adapters.modules.panel_pass import PanelPass
    from filter_mate.core.modules import choosers, kinds, model
    entry = dict(id='m1.w1', kind=kind, layer_id=layer.id(), layer_name=layer.name(), field=field, title='')
    mode = options.get('mode')
    row = kinds.get(kind).make(entry, **{key: value for key, value in options.items() if key != 'mode'})
    if mode == 'several':
        row['mode'] = choosers.MULTIPLE
    if choice.get('mode') == 'expression':
        row.update(mode=choosers.CUSTOM, expression=choice['expression'])
    else:
        row.update(choice)
    module = model.with_row([model.make_module([], 'Origins')], 'm1', row)[0]
    reports = []
    operation = PanelPass(module, project=project, launch=lambda *a: False,
                          environment=lambda: {'project_layers': known}, on_done=reports.append)
    assert operation.start() and len(reports) == 1
    operation.close()
    return module, reports[0]


def panels(work):
    number = 0
    for store in STORES:
        for joined in (True, False):
            origin = 'joined' if joined else 'virtual'
            for label, kind, field, options, choice, expected in widgets(joined):
                number += 1
                label = f'{store}, {origin} field, {label}'
                try:
                    layer, _owners = stored(work, store, number)
                    known = base.entries(layer)
                    module, report = panel_pass(layer, kind, field, options, choice, known)
                    judge(label, layer, expected, told(report))
                except Exception as exc:
                    traceback.print_exc()
                    check(f"{label}: no error", False, f"{type(exc).__name__}: {exc}")
                project.clear()


def twice_and_back(work):
    """Filtrer again with another choice, then with none: what the panel wrote is taken out, not stacked."""
    from filter_mate.adapters.modules.panel_pass import PanelPass
    from filter_mate.core.modules import kinds, model
    for number, store in enumerate(STORES, 100):
        label = f'{store}, joined field, filtered again'
        try:
            layer, _owners = stored(work, store, number)
            known = base.entries(layer)
            layer.setSubsetString('"num" < 10')
            row = kinds.get('values').make(dict(id='m1.w1', kind='values', layer_id=layer.id(), layer_name=layer.name(),
                                                field='owners_owner', title=''), values=['Ann', 'Bob'])
            row['chosen'] = ['Ann']
            module = model.with_row([model.make_module([], 'Origins')], 'm1', row)[0]
            for chosen, expected in ((['Ann'], ODD), (['Bob'], EVEN), (['Ann', 'Bob'], EVERY)):
                module['rows'][0]['chosen'] = chosen
                reports = []
                operation = PanelPass(module, project=project, launch=lambda *a: False,
                                      environment=lambda: {'project_layers': known}, on_done=reports.append)
                assert operation.start() and len(reports) == 1
                module['applied'] = reports[0].applied
                wanted = [name for name in expected if int(name[1:]) < 10]
                kept = names(layer)
                check(f"{label}, {'+'.join(chosen)}", kept == wanted and not told(reports[0]),
                      f"keeps {kept} by {layer.subsetString()[:120]!r} {told(reports[0])}")
            check(f"{label}: its own filter is back", layer.subsetString().strip('()') == '"num" < 10',
                  layer.subsetString())
        except Exception as exc:
            traceback.print_exc()
            check(f"{label}: no error", False, f"{type(exc).__name__}: {exc}")
        project.clear()


def special_values(work):
    """A value with a quote and a backslash of a joined field: QGIS reads the list, not the source."""
    for number, store in enumerate(STORES, 150):
        label = f'{store}, joined field, a value with a quote and a backslash'
        try:
            layer, owners = stored(work, store, number)
            value = "L'a\\nne"
            column = owners.fields().indexOf('owner')
            first = next(f for f in owners.getFeatures() if f['code'] == 'a')
            owners.dataProvider().changeAttributeValues({first.id(): {column: value}})
            layer.updateFields()
            join = layer.vectorJoins()[0]
            layer.removeJoin(owners.id())
            layer.addJoin(join)
            known = base.entries(layer)
            _module, report = panel_pass(layer, 'values', 'owners_owner', dict(values=[value, 'Bob']),
                                         dict(chosen=[value]), known)
            judge(label, layer, ODD, told(report))
        except Exception as exc:
            traceback.print_exc()
            check(f"{label}: no error", False, f"{type(exc).__name__}: {exc}")
        project.clear()


def nothing_kept(work):
    """Two widgets of joined fields that keep nothing together: said, and nothing filtered."""
    from filter_mate.adapters.modules.panel_pass import PanelPass
    from filter_mate.core.modules import kinds, model
    layer, _owners = stored(work, 'GeoPackage', 180)
    known = base.entries(layer)
    module = model.make_module([], 'Nothing')
    for row_id, field, values, chosen in (('m1.w1', 'owners_owner', ['Ann', 'Bob'], ['Ann']),
                                          ('m1.w2', 'owners_score', [5, 9], [9])):
        row = kinds.get('values').make(dict(id=row_id, kind='values', layer_id=layer.id(), layer_name=layer.name(),
                                            field=field, title=''), values=values)
        row['chosen'] = chosen
        module = model.with_row([module], 'm1', row)[0]
    reports = []
    operation = PanelPass(module, project=project, launch=lambda *a: False,
                          environment=lambda: {'project_layers': known}, on_done=reports.append)
    assert operation.start() and len(reports) == 1
    check('two joined fields that keep nothing together: said, nothing filtered',
          bool(reports[0].error) and names(layer) == EVERY and layer.name() in reports[0].error,
          f"{reports[0].error!r} {layer.subsetString()!r}")
    project.clear()


def chart(work):
    """A click in a chart of such a field stays a selection: no condition of the layer can say it."""
    from filter_mate.adapters.modules.rows import pick_field_refusal
    layer, _owners = stored(work, 'GeoPackage', 200)
    assert names(layer) == EVERY and {f['owners_owner'] for f in layer.getFeatures()} == {'Ann', 'Bob'}
    for field in ('owners_owner', 'upper_code'):
        row = dict(layer_id=layer.id(), layer_name=layer.name(), field=field, mode='categories')
        check(f"GeoPackage, a chart of {field}: its click is not a filter", bool(pick_field_refusal(row)))
    project.clear()


def launcher(known):
    """What FilterMateApp.run_native_filter does with the task of a spatial step."""
    import threading
    from filter_mate.core.tasks.filter_task import FilterEngineTask

    def launch(parameters, finished):
        task = FilterEngineTask('filter', 'filter', parameters)
        done = {}
        worker = threading.Thread(target=lambda: done.update(result=task.run()), daemon=True)
        worker.start()
        while worker.is_alive():
            worker.join(0.02)
            base.app.processEvents()
        task.finished(bool(done.get('result')))
        base.app.processEvents()
        finished({'status': 'completed' if done.get('result') else 'failed'})
        return True
    return launch


def target_layer(number):
    layer = memory('Point?crs=EPSG:2154&field=name:string', f'targets{number}',
                   [(point(i), (f'p{i:02d}',)) for i in range(COUNT)])
    project.addMapLayer(layer)
    return layer


def spatial_filters(work):
    """The spatial filter of a panel whose source features are chosen on such a field."""
    from filter_mate.adapters.modules.panel_pass import PanelPass
    from filter_mate.core.modules import kinds, model
    number = 300
    for store in ('GeoPackage', 'memory', 'CSV'):
        for field, value in (('owners_owner', 'Ann'), ('upper_code', 'A')):
            for label, mode, expression, chosen in (
                    ('chosen values', 'multiple_selection', '', [value]),
                    ('expression', 'custom_selection', f'"{field}" = \'{value}\'', [])):
                number += 1
                label = f'{store}, spatial filter, {label} of {field}'
                try:
                    layer, _owners = stored(work, store, number)
                    target = target_layer(number)
                    known = base.entries(layer, target)
                    row = kinds.get('spatial').make(
                        dict(id='m1.w1', kind='spatial', layer_id=layer.id(), layer_name=layer.name(), field='', title=''),
                        key=field, key_numeric=False, mode=mode, expression=expression, chosen=chosen,
                        targets=[dict(layer_id=target.id(), layer_name=target.name())], predicates=['Intersect'])
                    row.update(mode=mode, expression=expression, chosen=chosen, key=field)
                    module = model.with_row([model.make_module([], 'Around')], 'm1', row)[0]
                    reports = []
                    environment = dict(project_layers=known, **base.STATE)
                    operation = PanelPass(module, project=project, launch=launcher(known),
                                          environment=lambda: environment, on_done=reports.append)
                    assert operation.start()
                    for _ in range(200):
                        if reports:
                            break
                        base.app.processEvents()
                    said = told(reports[0])
                    judge(label + ', source', layer, ODD, said)
                    judge(label + ', target', target, ODD, said)
                except Exception as exc:
                    traceback.print_exc()
                    check(f"{label}: no error", False, f"{type(exc).__name__}: {exc}")
                project.clear()


def dock(work):
    """FILTERING on an expression, and Filter from the features EXPLORING chose, on such a field."""
    from filter_mate.adapters.native_filter.choice import ChoiceReading
    from filter_mate.adapters.native_filter.parameters import native_filter_parameters
    number = 400
    for store in STORES:
        for field, value in (('owners_owner', 'Ann'), ('upper_code', 'A')):
            for label in ('FILTERING, expression', 'EXPLORING, several'):
                number += 1
                label = f'{store}, {label} on {field}'
                try:
                    layer, _owners = stored(work, store, number)
                    known = base.entries(layer)
                    expression = f'"{field}" = \'{value}\''
                    if label.split(', ')[1].startswith('FILTERING'):
                        features, written = base.written(expression)(layer, known, None)
                    else:
                        features, written = base.several(layer, known, ODD)
                    settings = {'has_layers_to_filter': False, 'layers_to_filter': [], 'has_geometric_predicates': False,
                                'geometric_predicates': [], 'has_buffer_value': False, 'buffer_value': 0.0,
                                'has_combine_operator': False}
                    bar = qgis.utils.iface.messageBar()
                    bar.reset_mock()
                    launcher(known)(native_filter_parameters(
                        layer, ChoiceReading(features=features, expression=written), settings, project_layers=known,
                        project=project, **base.STATE), lambda outcome: None)
                    said = ' '.join(text for call in bar.method_calls for text in call.args
                                    if isinstance(text, str) and text != 'FilterMate')
                    print(f"INFO  {label}: EXPLORING wrote {str(written)[:90]!r}; message bar {said[:200]!r}", flush=True)
                    kept = names(layer)
                    judge(label, layer, ODD, said if kept == EVERY else '')
                except Exception as exc:
                    traceback.print_exc()
                    check(f"{label}: no error", False, f"{type(exc).__name__}: {exc}")
                project.clear()


def main():
    work = tempfile.mkdtemp(prefix='fm_joined_')
    plugins = os.path.join(work, 'plugins')
    shutil.copytree(base.REPO, os.path.join(plugins, base.PACKAGE), ignore=shutil.ignore_patterns(*base.EXCLUDED))
    sys.path.insert(0, plugins)
    sys.path.append(os.path.join(QgsApplication.pkgDataPath(), 'python', 'plugins'))
    qgis.utils.iface = MagicMock(name='iface')
    print(f"INFO  QGIS {Qgis.QGIS_VERSION}", flush=True)
    base.plugin_state(work)
    only = os.environ.get('FM_ONLY', '')
    for scenario in (panels, twice_and_back, special_values, nothing_kept, chart, spatial_filters, dock):
        if only and scenario.__name__ != only:
            continue
        try:
            scenario(work)
        except Exception as exc:
            traceback.print_exc()
            check(f"{scenario.__name__} raised {type(exc).__name__}: {exc}", False)
    failed = base.results.count('FAIL')
    print(f"\n{base.results.count('PASS')} passed, {failed} failed (QGIS {Qgis.QGIS_VERSION})", flush=True)
    shutil.rmtree(work, ignore_errors=True)
    sys.stdout.flush()
    os._exit(1 if failed else 0)


if __name__ == '__main__':
    main()
