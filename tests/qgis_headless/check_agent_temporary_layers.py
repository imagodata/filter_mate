# -*- coding: utf-8 -*-
"""The filters of the plugin on the GeoPackages of the agent: files of the temporary folder of QGIS, against /vsimem.

2026-11-29: the agent's store moved from GDAL ``/vsimem`` to a folder of QGIS' temporary folder
(``adapters/agent/data_store.py``); a ``memory`` layer was weighed first and set aside (key lists rescanned at each
read, refused by the dock beyond 5,000 keys). The same buildings are held as a GeoPackage of the store and, as before,
on ``/vsimem``, both opened by the ``ogr`` provider. On each, the agent filters as the model asks it, through its tool
executor (``cross_filter`` and ``apply_filter``): source and target of either kind, predicates, a buffer, AND / OR /
AND NOT after a first filter, a previous attribute filter combined with a spatial one. Every expected count comes from
GDAL (``ogr.Geometry``) and from Python on the attributes, not from QGIS nor the plugin. The times of adding,
filtering and counting are printed raw (``TIME`` lines). The filters of the dock on the same files:
``run_gui_smoke.py`` with ``FM_ONLY=temporary`` and ``FM_ONLY=agent_temporary``.

    docker run --rm -v "$PWD:/src:ro" qgis/qgis:ltr python3 /src/tests/qgis_headless/check_agent_temporary_layers.py

``FM_SIZES`` (default ``3000,300000``): the numbers of buildings, a grid of 10 m squares 20 m apart. ``FM_BIG_ZONE``
(default 1): the 300,000 case also keeps about 30,000 buildings. Prints one
``PASS`` / ``FAIL`` line per check and ``N passed, M failed``; exits with 1 when one fails.
"""
import os
import shutil
import sys
import tempfile
import time
import traceback

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from osgeo import gdal, ogr  # noqa: E402
from qgis.core import (  # noqa: E402
    Qgis, QgsApplication, QgsFeature, QgsFeatureRequest, QgsGeometry, QgsProject, QgsVectorFileWriter,
    QgsVectorLayer,
)

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.environ.get('FM_REPO') or os.path.dirname(os.path.dirname(HERE))
PACKAGE = 'filter_mate'
EXCLUDED = ('.git', '.github', '.claude', '.serena', '_bmad', '_bmad-output', 'dist', 'build', 'scripts',
            'knowledge', 'website', 'tests', 'docs', 'logs', '__pycache__', '*.pyc', 'test_*.py')
X0, Y0 = 600000.0, 6600000.0  # Lambert-93
STEP, SIDE = 20.0, 10.0  # a building every 20 m, 10 m wide: a gap of 10 m between two
BUFFER = 15.0  # zone edges run in the middle of a gap: the buildings are 5, 7.07, 25 m... away, none near 15 m

app = QgsApplication([], False)
app.initQgis()
project = QgsProject.instance()
RESULTS = []
CASE = ['']  # the case under way, in the TIME lines


def check(label, expected, got, detail=''):
    status = 'PASS' if expected == got else 'FAIL'
    RESULTS.append(status)
    print(f"{status} {label}: expected {expected}, got {got}" + (f"  {detail}" if detail else ''), flush=True)


def timed(label, function):
    started = time.perf_counter()
    value = function()
    elapsed = time.perf_counter() - started
    print(f"TIME {label}: {elapsed * 1000:.1f} ms", flush=True)
    return value, elapsed


# --- the data -------------------------------------------------------------------------------------------------------

def grid_shape(count):
    """Columns and rows of a grid of about ``count`` buildings, 6 columns for 5 rows."""
    rows = max(1, int(round((count * 5 / 6) ** 0.5)))
    return max(1, int(round(count / rows))), rows


def zone(col0, col1, row0, row1):
    """The rectangle around columns col0..col1-1 and rows row0..row1-1, its edges in the middle of the gaps."""
    x_min, x_max = X0 + STEP * col0 - 5, X0 + STEP * col1 - 5
    y_min, y_max = Y0 + STEP * row0 - 5, Y0 + STEP * row1 - 5
    return f'POLYGON(({x_min} {y_min}, {x_max} {y_min}, {x_max} {y_max}, {x_min} {y_max}, {x_min} {y_min}))'


def zones_for(cols, rows):
    """Zones A, B (overlapping A), C (overlapping both) and a big one, in proportion to the grid."""
    def part(a, b, c, d):
        return zone(int(cols * a), int(cols * b), int(rows * c), int(rows * d))
    small = cols > 200  # 300,000 buildings: A keeps about 2,000 of them, not 60,000
    if small:
        result = {'A': part(0.17, 0.25, 0.20, 0.28), 'B': part(0.21, 0.30, 0.24, 0.33),
                  'C': part(0.23, 0.33, 0.18, 0.26)}
        if os.environ.get('FM_BIG_ZONE', '1') == '1':
            result['BIG'] = part(0.17, 0.50, 0.20, 0.50)
        return result
    return {'A': part(0.17, 0.5, 0.2, 0.6), 'B': part(0.33, 0.75, 0.3, 0.8), 'C': part(0.4, 0.9, 0.1, 0.5),
            'BIG': part(0.0, 0.7, 0.0, 1.0)}


def buildings(cols, rows):
    """(bid, wkt, height, kind) of each building, in the order of their ids."""
    rows_out = []
    for row in range(rows):
        for col in range(cols):
            bid = row * cols + col + 1
            x, y = X0 + STEP * col, Y0 + STEP * row
            wkt = f'POLYGON(({x} {y}, {x + SIDE} {y}, {x + SIDE} {y + SIDE}, {x} {y + SIDE}, {x} {y}))'
            rows_out.append((bid, wkt, float((bid * 7) % 40) + 0.5, 'house' if bid % 3 else 'shop'))
    return rows_out


def memory_layer(name, uri_fields, rows, wkb='Polygon'):
    layer = QgsVectorLayer(f'{wkb}?crs=EPSG:2154&{uri_fields}', name, 'memory')
    features = []
    for values in rows:
        feature = QgsFeature(layer.fields())
        feature.setGeometry(QgsGeometry.fromWkt(values[1]))
        feature.setAttributes([values[0]] + list(values[2:]))
        features.append(feature)
    layer.dataProvider().addFeatures(features)
    layer.updateExtents()
    return layer


def gpkg_copy(layer, file_name, vsimem=False):
    """``layer`` written as a GeoPackage, and the path: a file of the agent's store (the temporary folder of QGIS,
    since 2026-11-29), or on GDAL /vsimem, where the store was before."""
    import uuid
    from filter_mate.adapters.agent import data_store
    path = f"/vsimem/fm-bench-{uuid.uuid4().hex}/{file_name}" if vsimem else data_store.new_path(file_name)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = 'GPKG'
    options.layerName = os.path.splitext(file_name)[0]
    context = project.transformContext()
    writer = getattr(QgsVectorFileWriter, 'writeAsVectorFormatV3', None)
    result = (writer or QgsVectorFileWriter.writeAsVectorFormatV2)(layer, path, context, options)
    assert result[0] == QgsVectorFileWriter.NoError, result
    return path


def ogr_ids(rows, zone_wkt, test):
    polygon = ogr.CreateGeometryFromWkt(zone_wkt)
    kept = set()
    for bid, wkt, _height, _kind in rows:
        shape = ogr.CreateGeometryFromWkt(wkt)
        if test == 'intersects' and shape.Intersects(polygon):
            kept.add(bid)
        elif test == 'within' and shape.Within(polygon):
            kept.add(bid)
        elif test == 'buffer' and shape.Distance(polygon) <= BUFFER:
            kept.add(bid)
        elif test == 'disjoint' and not shape.Intersects(polygon):
            kept.add(bid)
    return kept


# --- the filters ----------------------------------------------------------------------------------------------------

def make_tool():
    from filter_mate.adapters.public_api.filter_mate_public_api import FilterMatePublicAPI
    from filter_mate.core.agent.messages import ToolCallPart
    from filter_mate.core.agent.tool_catalog import chat_tools
    from filter_mate.core.agent.tool_executor import ToolExecutor
    from filter_mate.filtermate_api.agent_tools import build_handlers
    from filter_mate.filtermate_api.accessors.qgis import QGISFilterMateAccessor
    accessor = QGISFilterMateAccessor(FilterMatePublicAPI(None), None)
    executor = ToolExecutor(chat_tools(), build_handlers(accessor, os.path.join(tempfile.mkdtemp(), 'exports')))

    def tool(name, **arguments):
        result = executor.execute(ToolCallPart('c', name, arguments))
        return result.is_error, result.content
    return tool


def kept_bids(layer):
    request = QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry).setSubsetOfAttributes(['bid'],
                                                                                                    layer.fields())
    return {feature['bid'] for feature in layer.getFeatures(request)}


def counted(label, layer):
    """The features of ``layer`` as QGIS counts and reads them, each timed."""
    count, _ = timed(f'{label}: featureCount()', layer.featureCount)
    bids, _ = timed(f'{label}: read of the attribute bid', lambda: kept_bids(layer))
    return count, bids


def cross(tool, label, source, target, zone_name, predicates, operator=None, buffer=0.0):
    source.selectByExpression(f"\"zid\" = '{zone_name}'")
    arguments = {'source_layer': source.id(), 'target_layers': [target.id()], 'predicates': predicates,
                 'buffer': buffer}
    if operator:
        arguments['operator'] = operator
    (error, content), _ = timed(f'{label}: cross_filter tool', lambda: tool('cross_filter', **arguments))
    if error:
        print(f"INFO {label}: refused: {content[:400]}", flush=True)
    return error, content


def scenarios(tool, size_label, rows, zones, source, target, flavour):
    label = f"{size_label} {flavour}"
    expected = {name: ogr_ids(rows, wkt, 'intersects') for name, wkt in zones.items()}
    every = {bid for bid, *_rest in rows}

    def run(case, wanted, steps):
        CASE[0] = case
        target.setSubsetString('')
        refusal = ''
        try:
            for step in steps:
                error, content = step()
                if error:
                    refusal = content[:200]
                    break
            count, bids = counted(f"{label} {case}", target)
        except Exception as exc:  # noqa: BLE001 - one case must not hide the others
            traceback.print_exc()
            check(f"{label} {case} raised {type(exc).__name__}: {exc}", 'no error', 'error')
            return
        subset = target.subsetString()
        # What the features read say, not featureCount(): from QGIS 3.26 a GeoPackage table of 100,000 features or
        # more answers it without its filter (check_gpkg_feature_count.py); the plugin counts by itself.
        check(f"{label} {case}", (len(wanted), True, ''), (len(bids), bids == wanted, refusal),
              f"featureCount()={count} subset={subset[:90]!r} ({len(subset)} chars)")

    def spatial(zone_name, predicates, operator=None, buffer=0.0):
        return lambda: cross(tool, f"{label} {CASE[0]}", source, target, zone_name, predicates, operator, buffer)

    run('intersects A', expected['A'], [spatial('A', ['Intersect'])])
    run('are within A', ogr_ids(rows, zones['A'], 'within'), [spatial('A', ['Are within'])])
    run(f'intersects A buffered {BUFFER:g} m', ogr_ids(rows, zones['A'], 'buffer'),
        [spatial('A', ['Intersect'], buffer=BUFFER)])
    run('disjoint A', ogr_ids(rows, zones['A'], 'disjoint'), [spatial('A', ['Disjoint'])])
    for operator, wanted in (('OR', expected['A'] | expected['B']), ('AND', expected['A'] & expected['B']),
                             ('AND NOT', expected['A'] - expected['B'])):
        run(f'A then {operator} B', wanted, [spatial('A', ['Intersect']), spatial('B', ['Intersect'], operator)])
    run('A, OR B, AND C', (expected['A'] | expected['B']) & expected['C'],
        [spatial('A', ['Intersect']), spatial('B', ['Intersect'], 'OR'), spatial('C', ['Intersect'], 'AND')])
    houses = {bid for bid, _wkt, _height, kind in rows if kind == 'house'}
    tall = {bid for bid, _wkt, height, _kind in rows if height > 20}

    def attribute(expression, operator=None):
        arguments = {'layer_name': target.id(), 'expression': expression}
        if operator:
            arguments['operator'] = operator
        return lambda: timed(f"{label} {CASE[0]}: apply_filter tool", lambda: tool('apply_filter', **arguments))[0]

    run('apply_filter "height" > 20', tall, [attribute('"height" > 20')])
    run('apply_filter "height" > 20, AND "kind" = house', tall & houses,
        [attribute('"height" > 20'), attribute('"kind" = \'house\'', 'AND')])
    run('house filter, then OR intersects B', houses | expected['B'],
        [attribute('"kind" = \'house\''), spatial('B', ['Intersect'], 'OR')])
    run('house filter, then AND intersects B', houses & expected['B'],
        [attribute('"kind" = \'house\''), spatial('B', ['Intersect'], 'AND')])
    run('A, then AND NOT house filter', expected['A'] - houses,
        [spatial('A', ['Intersect']), attribute('"kind" = \'house\'', 'AND NOT')])
    if 'BIG' in zones:
        run('intersects BIG', expected['BIG'], [spatial('BIG', ['Intersect'])])
        run('BIG then OR B', expected['BIG'] | expected['B'],
            [spatial('BIG', ['Intersect']), spatial('B', ['Intersect'], 'OR')])
    target.setSubsetString('')
    assert every == kept_bids(target)


def main():
    work = tempfile.mkdtemp(prefix='fm_temporary_layers_')
    plugins = os.path.join(work, 'plugins')
    shutil.copytree(REPO, os.path.join(plugins, PACKAGE), ignore=shutil.ignore_patterns(*EXCLUDED))
    sys.path.insert(0, plugins)
    sys.path.append(os.path.join(QgsApplication.pkgDataPath(), 'python', 'plugins'))
    os.environ['FILTERMATE_LOG_DIR'] = os.path.join(work, 'logs')
    from processing.core.Processing import Processing
    Processing.initialize()
    print(f"INFO QGIS {Qgis.QGIS_VERSION}, GDAL {gdal.__version__}, plugin copied from {REPO}", flush=True)
    tool = make_tool()
    fields = 'field=bid:integer&field=height:double&field=kind:string(20)'
    for size in [int(value) for value in os.environ.get('FM_SIZES', '3000,300000').split(',') if value]:
        cols, rows_count = grid_shape(size)
        rows = buildings(cols, rows_count)
        size_label = f"{len(rows):,} buildings"
        zones = zones_for(cols, rows_count)
        zone_rows = [(name, wkt) for name, wkt in zones.items()]
        kept = {name: len(ogr_ids(rows, wkt, 'intersects')) for name, wkt in zone_rows}
        print(f"--- {size_label} ({cols} x {rows_count}); zones keep {kept}", flush=True)
        # Adding: the GeoPackage of the store (a file of the temporary folder of QGIS) and, as before 2026-11-29, on
        # /vsimem, both written from the same memory layer.
        source_memory = QgsVectorLayer('Polygon?crs=EPSG:2154&field=zid:string(4)', 'zones memory', 'memory')
        features = []
        for name, wkt in zone_rows:
            feature = QgsFeature(source_memory.fields())
            feature.setGeometry(QgsGeometry.fromWkt(wkt))
            feature.setAttributes([name])
            features.append(feature)
        source_memory.dataProvider().addFeatures(features)
        made, _ = timed(f"{size_label}: memory layer built (features from Python)",
                        lambda: memory_layer('buildings memory', fields, rows))
        layers = {}
        for flavour, vsimem in (('store', False), ('vsimem', True)):
            path, _ = timed(f"{size_label}: GeoPackage written ({flavour})",
                            lambda: gpkg_copy(made, 'buildings.gpkg', vsimem))
            layers[flavour], _ = timed(f"{size_label}: GeoPackage opened by OGR ({flavour})", lambda: QgsVectorLayer(
                f'{path}|layername=buildings', f'buildings {flavour}', 'ogr'))
            zones_path = gpkg_copy(source_memory, 'zones.gpkg', vsimem)
            layers['zones ' + flavour] = QgsVectorLayer(f'{zones_path}|layername=zones', f'zones {flavour}', 'ogr')
            timed(f"{size_label}: GeoPackage added to the project ({flavour})",
                  lambda: project.addMapLayer(layers[flavour]))
            project.addMapLayer(layers['zones ' + flavour])
        store, virtual = layers['store'], layers['vsimem']
        check(f"{size_label}: both layers hold every building", (len(rows), len(rows)),
              (len(kept_bids(store)), len(kept_bids(virtual))))
        check(f"{size_label}: the GeoPackage of the store is temporary for QGIS, the one on /vsimem is not",
              (True, False), (store.isTemporary(), virtual.isTemporary()))
        pairs = [('store', 'store'), ('vsimem', 'vsimem')]
        if len(rows) <= 10000:
            pairs += [('store', 'vsimem'), ('vsimem', 'store')]  # the mixed pairs once, on the small grid
        for target, source in pairs:
            scenarios(tool, size_label, rows, zones, layers['zones ' + source], layers[target],
                      f"{target} GeoPackage target, {source} GeoPackage source")
        project.removeAllMapLayers()
    failed = RESULTS.count('FAIL')
    print(f"\n{RESULTS.count('PASS')} passed, {failed} failed (QGIS {Qgis.QGIS_VERSION})", flush=True)
    shutil.rmtree(work, ignore_errors=True)
    sys.stdout.flush()
    os._exit(1 if failed else 0)  # skip the QGIS teardown, it may crash on exit


if __name__ == '__main__':
    try:
        main()
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        os._exit(2)
