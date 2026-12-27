"""Do $area, $length and $perimeter measure in square metres and metres on the ellipsoid in what the agent runs?

2026-11-29: ``native:extractbyexpression`` with ``$area >= 10000`` on a layer in EPSG:4326 kept nothing: the measure was
planar, in square degrees. This bench builds squares and lines of known size in Lambert-93, reprojects them to the CRS of
the layer, runs the tools of the chat on projects of every CRS, with and without an ellipsoid and in other units than
metres, and compares the counts to a truth measured on its own (QgsDistanceArea on the ellipsoid EPSG:7030).

    docker run --rm --user 1000:1000 -v "$PWD":/src:ro -e QT_QPA_PLATFORM=offscreen -e HOME=/tmp qgis/qgis:ltr \
        python3 /src/tests/qgis_headless/check_agent_measures.py

``FM_MEASURES=report`` prints the table and fails nothing (the state of main before a fix).
"""
import os
import sys
import tempfile
import traceback
import types
from pathlib import Path

sys.dont_write_bytecode = True
package = types.ModuleType('filter_mate')
package.__path__ = [os.environ.get('FM_REPO', '/src')]
sys.modules['filter_mate'] = package
work = Path(tempfile.mkdtemp(prefix='fm-measures-check-'))
os.environ['FILTERMATE_LOG_DIR'] = str(work / 'logs')

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsDistanceArea,
                       QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsUnitTypes, QgsVectorLayer)

app = QgsApplication([], False)
app.initQgis()
sys.path.append('/usr/share/qgis/python/plugins')
from processing.core.Processing import Processing
Processing.initialize()

REPORT = os.environ.get('FM_MEASURES') == 'report'
FAILURES = []
ROWS = []


def check(label, condition):
    print(('PASS ' if condition else 'FAIL ') + label, flush=True)
    if not condition:
        FAILURES.append(label)


def _unit(kind, flat, short):
    """A unit of QgsUnitTypes in every QGIS: scoped (3.30+, 4.x) or flat (3.22)."""
    holder = getattr(QgsUnitTypes, kind)
    for name in (short, flat):
        if hasattr(holder, name):
            return getattr(holder, name)
    return getattr(QgsUnitTypes, flat)


METRES = _unit('DistanceUnit', 'DistanceMeters', 'Meters')
SQUARE_METRES = _unit('AreaUnit', 'AreaSquareMeters', 'SquareMeters')
DEGREES = _unit('DistanceUnit', 'DistanceDegrees', 'Degrees')
SQUARE_DEGREES = _unit('AreaUnit', 'AreaSquareDegrees', 'SquareDegrees')
FEET = _unit('DistanceUnit', 'DistanceFeet', 'Feet')
MILES = _unit('DistanceUnit', 'DistanceMiles', 'Miles')
SQUARE_FEET = _unit('AreaUnit', 'AreaSquareFeet', 'SquareFeet')
ACRES = _unit('AreaUnit', 'AreaAcres', 'Acres')
HECTARES = _unit('AreaUnit', 'AreaHectares', 'Hectares')
KILOMETRES = _unit('DistanceUnit', 'DistanceKilometers', 'Kilometers')
SQUARE_KILOMETRES = _unit('AreaUnit', 'AreaSquareKilometers', 'SquareKilometers')

# Squares of 50, 100, 150, 200, 300 m (2 500 to 90 000 m2, perimeters 200 to 1 200 m) and lines of 100 to 5 000 m,
# drawn in Lambert-93 near Toulouse, then moved to the CRS of the layer.
CENTER = (574000.0, 6279000.0)
SIDES = [50, 100, 150, 200, 300]
LINES = [100, 400, 800, 1200, 5000]
L93 = QgsCoordinateReferenceSystem('EPSG:2154')


def _square(index, side):
    x0 = CENTER[0] + index * 1000
    y0 = CENTER[1]
    return QgsGeometry.fromPolygonXY([[QgsPointXY(x0, y0), QgsPointXY(x0 + side, y0), QgsPointXY(x0 + side, y0 + side),
                                       QgsPointXY(x0, y0 + side), QgsPointXY(x0, y0)]])


def _line(index, length):
    x0 = CENTER[0] + index * 1000
    return QgsGeometry.fromPolylineXY([QgsPointXY(x0, CENTER[1]), QgsPointXY(x0 + length, CENTER[1])])


def make_layer(kind, authid, project):
    crs = QgsCoordinateReferenceSystem(authid)
    transform = QgsCoordinateTransform(L93, crs, project.transformContext())
    layer = QgsVectorLayer(f"{'Polygon' if kind == 'polygon' else 'LineString'}?crs={authid}&field=name:string",
                           f'{kind} {authid}', 'memory')
    features = []
    for index, size in enumerate(SIDES if kind == 'polygon' else LINES):
        geometry = _square(index, size) if kind == 'polygon' else _line(index, size)
        geometry.transform(transform)
        feature = QgsFeature(layer.fields())
        feature.setAttributes([f'{kind[0]}{size}'])
        feature.setGeometry(geometry)
        features.append(feature)
    layer.dataProvider().addFeatures(features)
    project.addMapLayer(layer)
    return layer


def truth(layer, measure):
    """{name: value} in m or m2, measured on the ellipsoid EPSG:7030 from the geometry in the CRS of the layer."""
    calc = QgsDistanceArea()
    calc.setSourceCrs(layer.crs(), QgsProject.instance().transformContext())
    calc.setEllipsoid('EPSG:7030')
    out = {}
    for feature in layer.getFeatures():
        geometry = feature.geometry()
        if measure == 'area':
            out[feature['name']] = calc.measureArea(geometry)
        elif measure == 'perimeter':
            out[feature['name']] = calc.measurePerimeter(geometry)
        else:
            out[feature['name']] = calc.measureLength(geometry)
    return out


# (label, kind, expression, measure of the truth, threshold)
CASES = [
    ('$area >= 20000', 'polygon', '$area >= 20000', 'area', 20000),
    ('$perimeter >= 700', 'polygon', '$perimeter >= 700', 'perimeter', 700),
    ('$length >= 1000', 'line', '$length >= 1000', 'length', 1000),
    ('$area / 10000 >= 2', 'polygon', '$area / 10000 >= 2', 'area', 20000),
    # Web Mercator inflates the areas near Toulouse by 87 %: the square of 200 m would pass this threshold on its plane
    ('$area >= 50000', 'polygon', '$area >= 50000', 'area', 50000),
]
# What a planar function must give: metres, whatever the CRS of the layer (the input is reprojected to a CRS in metres).
PLANAR_CASES = [
    ('area($geometry) >= 20000', 'polygon', 'area($geometry) >= 20000'),
    ('area(buffer($geometry, 100)) >= 80000', 'polygon', 'area(buffer($geometry, 100)) >= 80000'),
    ('length($geometry) >= 1000', 'line', 'length($geometry) >= 1000'),
    ('"name" = \'p100\' OR perimeter($geometry) >= 700', 'polygon', '"name" = \'p100\' OR perimeter($geometry) >= 700'),
]


def l93_truth(layers_l93, name, kind):
    """The names a planar measure keeps on the geometries as they were drawn, in metres (Lambert-93)."""
    out = []
    for feature in layers_l93[kind].getFeatures():
        geometry = feature.geometry()
        if name.startswith('area($geometry)'):
            keep = geometry.area() >= 20000
        elif name.startswith('area(buffer'):
            keep = geometry.buffer(100, 8).area() >= 80000
        elif name.startswith('length'):
            keep = geometry.length() >= 1000
        else:
            keep = feature['name'] == 'p100' or geometry.length() >= 700
        if keep:
            out.append(feature['name'])
    return sorted(out)


def run(tools, project, layer, expression):
    """(sorted names kept or 'refused: ...', the answer of the tool or {})."""
    try:
        result = tools.run_algorithm('native:extractbyexpression', {'INPUT': layer.id(), 'EXPRESSION': expression})
    except ValueError as exc:
        return f'refused: {str(exc)[:60]}', {}
    output = project.mapLayer(result['layers'][0]['layer_id'])
    names = sorted(feature['name'] for feature in output.getFeatures())
    project.removeMapLayer(output.id())
    return names, result


def set_project(project, crs, ellipsoid, distance_unit, area_unit):
    project.clear()
    project.setCrs(QgsCoordinateReferenceSystem(crs))
    project.setEllipsoid(ellipsoid)
    project.setDistanceUnits(distance_unit)
    project.setAreaUnits(area_unit)


def as_qgis_reads(layer, expression):
    """{name: value} of an expression kept in the project, read as QGIS does when it draws or fills a form."""
    from qgis.core import QgsExpression, QgsExpressionContext, QgsExpressionContextUtils
    context = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(layer))
    parsed, values = QgsExpression(expression), {}
    parsed.prepare(context)
    for feature in layer.getFeatures():
        context.setFeature(feature)
        values[feature['name']] = parsed.evaluate(context)
    return values


def kept_rule(layer):
    """The areas a rule compares: sent twice, the second time as it was read back from the style."""
    from filter_mate.adapters.public_api import layer_style

    def draw(expression):
        layer_style.set_layer_style(layer.id(), 'rules', rules=[
            {'expression': expression, 'color': '#ff0000', 'label': 'large'}, {'color': '#cccccc'}])
        return layer.renderer().rootRule().children()[0].filterExpression()
    kept = draw(draw('$area >= 20000'))
    drawn = as_qgis_reads(layer, kept)
    expected = {name: value >= 20000 for name, value in truth(layer, 'area').items()}
    check(f'{layer.crs().authid()}: the rule {kept} draws the features of 20,000 m2 and more',
          {name: bool(value) for name, value in drawn.items()} == expected)
    return as_qgis_reads(layer, kept.split(' >= ')[0])


def kept_label(layer):
    from filter_mate.adapters.public_api import layer_style
    return as_qgis_reads(layer, layer_style.set_labels(layer.id(), expression='$area', enabled=True)['expression'])


def kept_default(layer):
    from filter_mate.adapters.public_api import forms
    forms.set_form(layer.id(), [{'field': 'a', 'default': '$area'}])
    return as_qgis_reads(layer, layer.defaultValueDefinition(layer.fields().lookupField('a')).expression())


def kept_as_it_is(project):
    """A project in square feet: an expression the layer already holds is not converted, a layer with no CRS is
    refused (QGIS measures it on the plane, in no unit)."""
    from qgis.core import QgsCoordinateReferenceSystem, QgsPalLayerSettings, QgsVectorLayerSimpleLabeling
    from filter_mate.adapters.public_api import layer_style
    set_project(project, 'EPSG:2154', 'EPSG:7030', FEET, SQUARE_FEET)
    layer = make_layer('polygon', 'EPSG:2154', project)
    settings = QgsPalLayerSettings()
    settings.fieldName, settings.isExpression = "round($area / 43560, 2) || ' ac'", True
    layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
    layer.setLabelsEnabled(True)
    sent = layer_style.set_labels(layer.id(), expression=settings.fieldName, size=14)['expression']
    check(f'a label the user wrote in feet is left as it is (got {sent})', sent == settings.fieldName)
    layer.setCrs(QgsCoordinateReferenceSystem())
    try:
        refused = layer_style.set_labels(layer.id(), expression='$area')['expression'] and ''
    except ValueError as exc:
        refused = str(exc)
    check(f'a layer with no CRS is refused in a project in square feet (got {refused!r})', 'no CRS' in refused)
    project.removeMapLayer(layer.id())


def kept_when_the_threshold_is_the_factor(project):
    """A threshold in metres worth the factor of the units of the project: one hectare (10000), one kilometre (1000),
    one square kilometre (1000000). From #289 to 27/12/2026 the factor read in the expression was taken for a
    conversion already made: the rule and the label were kept as written and read in the units of the project."""
    from filter_mate.adapters.public_api import layer_style

    def rule(layer, expression):
        layer_style.set_layer_style(layer.id(), 'rules', rules=[
            {'expression': expression, 'color': '#ff0000', 'label': 'large'}, {'color': '#cccccc'}])
        return layer.renderer().rootRule().children()[0].filterExpression()

    configs = [('feet/hectares', FEET, HECTARES, 'polygon', '$area >= 10000', 'area', 10000, '$area / 10000'),
               ('km/km2', KILOMETRES, SQUARE_KILOMETRES, 'line', '$length >= 1000', 'length', 1000, '$length / 1000'),
               ('km/km2', KILOMETRES, SQUARE_KILOMETRES, 'polygon', '$area >= 20000', 'area', 20000, '$area / 1000000'),
               ('km/km2', KILOMETRES, SQUARE_KILOMETRES, 'polygon', '$perimeter >= 1000', 'perimeter', 1000,
                '$perimeter / 1000')]
    for label, distance_unit, area_unit, kind, expression, measure, threshold, ratio in configs:
        set_project(project, 'EPSG:2154', 'EPSG:7030', distance_unit, area_unit)
        layer = make_layer(kind, 'EPSG:2154', project)
        wanted = truth(layer, measure)
        # sent twice: the second time as it was read back from the style, with a word more (sent as it is, the layer
        # already holds it and nothing reads it again)
        kept = rule(layer, rule(layer, expression) + ' AND "name" IS NOT NULL')
        drawn = {name: bool(value) for name, value in as_qgis_reads(layer, kept).items()}
        check(f'[{label}] the rule {expression} is kept as {kept} and draws the features of {threshold} and more '
              f'(got {sorted(name for name, shown in drawn.items() if shown)})',
              drawn == {name: value >= threshold for name, value in wanted.items()})
        divisor = float(ratio.split(' / ')[1])
        sent = layer_style.set_labels(layer.id(), expression=ratio, enabled=True)['expression']
        read = as_qgis_reads(layer, sent)
        check(f'[{label}] the label {ratio} is kept as {sent} and reads the measure in metres divided by {divisor:g}',
              all(abs(read.get(name, -1) - value / divisor) < value / divisor * 0.005 for name, value in wanted.items()))
        project.removeMapLayer(layer.id())


def others(project):
    """The other tools of the agent that evaluate $area, $length or a buffer: metres, or a refusal that says why."""
    from qgis.core import QgsCoordinateReferenceSystem as Crs, QgsField
    from qgis.PyQt.QtCore import QVariant
    from filter_mate.adapters.public_api import feature_edits, introspection, project_control
    configs = [('EPSG:4326 NONE', 'EPSG:4326', 'NONE', METRES, SQUARE_METRES, ''),
               ('EPSG:2154 EPSG:7030 feet/hectares', 'EPSG:2154', 'EPSG:7030', FEET, HECTARES,
                'distances in feet, areas in hectares'),
               ('EPSG:3857 EPSG:7030 feet/square feet', 'EPSG:3857', 'EPSG:7030', FEET, SQUARE_FEET,
                'distances in feet, areas in square feet'),
               ('EPSG:4326 EPSG:7030 miles/acres', 'EPSG:4326', 'EPSG:7030', MILES, ACRES,
                'distances in miles, areas in acres'),
               ('EPSG:3857 NONE', 'EPSG:3857', 'NONE', METRES, SQUARE_METRES, ''),
               ('EPSG:4326 EPSG:7030 metres', 'EPSG:4326', 'EPSG:7030', METRES, SQUARE_METRES, '')]
    for label, project_crs, ellipsoid, distance_unit, area_unit, units in configs:
        for layer_crs in ('EPSG:4326', 'EPSG:3857'):
            set_project(project, project_crs, ellipsoid, distance_unit, area_unit)
            polygons, lines = make_layer('polygon', layer_crs, project), make_layer('line', layer_crs, project)
            tag = f'[{label}] layer {layer_crs}'
            expected = sorted(key for key, value in truth(polygons, 'area').items() if value >= 20000)
            polygons.dataProvider().addAttributes([QgsField('a', QVariant.Double)])
            polygons.updateFields()
            # select_features and sample_features: the expression is read in metres whatever the project says
            project_control.select_features(polygons.id(), '$area >= 20000')
            names = sorted(feature['name'] for feature in polygons.selectedFeatures())
            check(f'{tag}: select_features $area >= 20000 keeps {expected} (got {names})', names == expected)
            rows = introspection.sample_features(polygons.id(), limit=10, expression='$area >= 20000')
            got = sorted(row['attributes']['name'] for row in rows['features'])
            check(f'{tag}: sample_features $area >= 20000 keeps {expected} (got {got})', got == expected)
            # layer_statistics: the unit it answers and the value agree with the ellipsoid
            stat = introspection.layer_statistics(polygons.id(), measure='area')
            total = sum(truth(polygons, 'area').values())
            check(f'{tag}: layer_statistics area is in m2, on an ellipsoid, within 0.5 % of {total:.0f} (got '
                  f'{stat["statistics"]["sum"]} {stat["unit"]}, {stat["ellipsoid"]})',
                  stat['unit'] == 'm2' and stat['ellipsoid'] and abs(stat['statistics']['sum'] - total) < total * 0.005)
            stat = introspection.layer_statistics(lines.id(), measure='length')
            total = sum(truth(lines, 'length').values())
            check(f'{tag}: layer_statistics length is in m within 0.5 % of {total:.0f} (got {stat["statistics"]["sum"]} '
                  f'{stat["unit"]})', stat['unit'] == 'm' and abs(stat['statistics']['sum'] - total) < total * 0.005)
            # update_features / add_field: a formula of $area is in m2
            feature_edits.update_features(polygons.id(), formulas={'a': '$area'}, expression='true')
            wanted = truth(polygons, 'area')
            gotten = {feature['name']: feature['a'] for feature in polygons.getFeatures()}
            check(f'{tag}: update_features $area is in m2 (p300: {gotten["p300"]:.0f} for {wanted["p300"]:.0f})',
                  all(abs(gotten[key] - value) < value * 0.005 for key, value in wanted.items()))
            polygons.rollBack()
            from filter_mate.adapters.public_api import fields_joins
            fields_joins.add_field(polygons.id(), 'surface', 'decimal', formula='$area / 10000')
            hectares = {feature['name']: feature['surface'] for feature in polygons.getFeatures()}
            check(f'{tag}: add_field $area / 10000 is in hectares (p300: {hectares["p300"]:.2f} for '
                  f'{wanted["p300"] / 10000:.2f})', all(abs(hectares[key] - value / 10000) < value / 10000 * 0.005
                                                      for key, value in wanted.items()))
            polygons.rollBack()
            # delete_features
            feature_edits.delete_features(polygons.id(), '$area < 20000')
            left = sorted(feature['name'] for feature in polygons.getFeatures())
            check(f'{tag}: delete_features $area < 20000 leaves {expected} (got {left})', left == expected)
            polygons.rollBack()
            # a style, a label or a form keeps the expression, read later with the settings of the project: refused with
            # no ellipsoid (these layers are in degrees or in Web Mercator), else in metres whatever its units
            risky = ellipsoid == 'NONE'
            for what, keep in (('a style rule', kept_rule), ('a label', kept_label), ('a default value', kept_default)):
                try:
                    read, refused = keep(polygons), None
                except ValueError as exc:
                    read, refused = {}, str(exc)
                if risky:
                    check(f'{tag}: {what} on $area is refused, saying why (got {refused})',
                          refused is not None and 'metres' in refused)
                else:
                    check(f'{tag}: {what} on $area is read by QGIS in m2 (p300: {read.get("p300")} for '
                          f'{wanted["p300"]:.0f}; {refused})',
                          all(abs(read.get(key, -1) - value) < value * 0.005 for key, value in wanted.items()))
            said = introspection.map_context()['project_units']
            check(f'{tag}: the units of the project are said when they are not metres (got {said!r})', said == units)
            check(f'{tag}: the settings of the project are left as they were',
                  (project.ellipsoid(), project.crs().authid()) == (ellipsoid, project_crs))
            project.removeMapLayer(polygons.id())
            project.removeMapLayer(lines.id())
        # a buffer of the filters: 100 m is 100 m (the area of the disc, in m2, measured on the ellipsoid)
        from filter_mate.adapters.qgis.coverage_layers.source_jobs import FixedGeometrySourceJob
        for layer_crs in ('EPSG:4326', 'EPSG:3857', 'EPSG:2154'):
            set_project(project, project_crs, ellipsoid, distance_unit, area_unit)
            anchor = make_layer('polygon', layer_crs, project)
            point = QgsGeometry.fromPointXY(QgsPointXY(*CENTER))
            point.transform(QgsCoordinateTransform(L93, Crs(layer_crs), project.transformContext()))
            job = FixedGeometrySourceJob(anchor, point.asWkt())
            request = types.SimpleNamespace(buffer_value=100.0, buffer_segments=16, buffer_type='Round', methods=())
            try:
                disc = job.compute(request, lambda: False)
            except Exception as exc:  # the type of the buffer in this version
                print(f'INFO buffer not computed in {layer_crs}: {exc}')
                project.removeMapLayer(anchor.id())
                continue
            calc = QgsDistanceArea()
            calc.setSourceCrs(Crs(layer_crs), project.transformContext())
            calc.setEllipsoid('EPSG:7030')
            area = calc.measureArea(disc)
            check(f'[{label}] a buffer of 100 on a source in {layer_crs} is a disc of 100 m ({area:.0f} m2 for 31416)',
                  abs(area - 31416) < 31416 * 0.02)
            project.removeMapLayer(anchor.id())


def distances(project):
    """The distance of an algorithm is in metres: native:buffer, and a provider that needs files (gdal)."""
    from filter_mate.adapters.public_api import processing_tools as tools
    set_project(project, 'EPSG:4326', 'NONE', METRES, SQUARE_METRES)
    reference = make_layer('polygon', 'EPSG:2154', project)
    wanted = {feature['name']: feature.geometry().buffer(100, 16).area() for feature in reference.getFeatures()}
    for algorithm, label in (('native:buffer', 'native'), ('gdal:buffervectors', 'GDAL, a file provider')):
        for layer_crs in ('EPSG:4326', 'EPSG:3857', 'EPSG:2154'):
            layer = make_layer('polygon', layer_crs, project)
            parameters = {'INPUT': layer.id(), 'DISTANCE': 100}
            if label == 'native':
                parameters['SEGMENTS'] = 16
            else:
                parameters['GEOMETRY'] = 'geom'  # the geometry column of the GeoPackage the layer is copied to
            try:
                result = tools.run_algorithm(algorithm, parameters)
            except ValueError as exc:
                check(f'{label} buffer of 100 on a layer in {layer_crs} ran ({str(exc)[:100]})', False)
                project.removeMapLayer(layer.id())
                continue
            if not result['layers']:
                check(f'{label} buffer of 100 on a layer in {layer_crs} made a layer ({result})', False)
                project.removeMapLayer(layer.id())
                continue
            output = project.mapLayer(result['layers'][0]['layer_id'])
            calc = QgsDistanceArea()
            calc.setSourceCrs(output.crs(), project.transformContext())
            calc.setEllipsoid('EPSG:7030')
            areas = {feature['name']: calc.measureArea(feature.geometry()) for feature in output.getFeatures()}
            right = bool(areas) and all(abs(areas[key] - wanted[key]) < wanted[key] * 0.02 for key in wanted)
            told = result.get('measures', {})
            check(f'{label} buffer of 100 on a layer in {layer_crs}: 100 m around (p200: {areas.get("p200", 0):.0f} m2 '
                  f'for {wanted["p200"]:.0f}, in {output.crs().authid()})', right)
            check(f'{label} buffer of 100 on a layer in {layer_crs}: the answer says '
                  f'{"the CRS gone to" if layer_crs != "EPSG:2154" else "its unit"} ({told})',
                  bool(told.get('reprojected')) if layer_crs != 'EPSG:2154'
                  else ('metres' in told.get('unit', '') and not told.get('reprojected')))
            project.removeMapLayer(output.id())
            project.removeMapLayer(layer.id())
    default_distance(project, tools, reference)
    project.removeMapLayer(reference.id())


def default_distance(project, tools, reference):
    """Audit of 2026-11-30: a buffer without DISTANCE takes its default (10) in metres too (T11), and the reprojection
    runs in a task under the busy guard, where Stop reaches it (T5)."""
    from filter_mate.adapters.public_api import operations
    wanted = {feature['name']: feature.geometry().buffer(10, 16).area() for feature in reference.getFeatures()}
    layer = make_layer('polygon', 'EPSG:4326', project)
    original, guarded = tools._reprojected, []

    def reprojected(*args):
        guarded.append(tools.RUNNING_LABEL in operations._RUNNING)
        return original(*args)
    tools._reprojected = reprojected
    try:
        result = tools.run_algorithm('native:buffer', {'INPUT': layer.id(), 'SEGMENTS': 16})
    except ValueError as exc:
        check(f'native buffer with its default distance on a layer in EPSG:4326 ran ({str(exc)[:100]})', False)
        project.removeMapLayer(layer.id())
        return
    finally:
        tools._reprojected = original
    check(f'the reprojection to metres ran under the busy guard ({guarded})', guarded == [True])
    check('the busy guard is released after the run', not operations._RUNNING)
    output = project.mapLayer(result['layers'][0]['layer_id']) if result['layers'] else None
    areas = {}
    if output is not None:
        calc = QgsDistanceArea()
        calc.setSourceCrs(output.crs(), project.transformContext())
        calc.setEllipsoid('EPSG:7030')
        areas = {feature['name']: calc.measureArea(feature.geometry()) for feature in output.getFeatures()}
    right = bool(areas) and all(abs(areas[key] - wanted[key]) < wanted[key] * 0.02 for key in wanted)
    check(f'native buffer with its default distance on a layer in EPSG:4326: 10 m around (p200: '
          f'{areas.get("p200", 0):.0f} m2 for {wanted["p200"]:.0f}), said reprojected '
          f'({result.get("measures", {}).get("reprojected")})',
          right and bool(result.get('measures', {}).get('reprojected')))
    if output is not None:
        project.removeMapLayer(output.id())
    project.removeMapLayer(layer.id())


def main():
    from filter_mate.adapters.public_api import processing_tools as tools
    project = QgsProject.instance()
    metres = (METRES, SQUARE_METRES)
    projects = []
    for project_crs in ('EPSG:4326', 'EPSG:2154', 'EPSG:3857'):
        for ellipsoid in ('NONE', 'EPSG:7030'):
            projects.append((f'{project_crs} {ellipsoid}', project_crs, ellipsoid) + metres)
    projects.append(('EPSG:4326 EPSG:7030 degrees', 'EPSG:4326', 'EPSG:7030', DEGREES, SQUARE_DEGREES))
    projects.append(('EPSG:2154 EPSG:7030 feet/hectares', 'EPSG:2154', 'EPSG:7030', FEET, HECTARES))
    projects.append(('EPSG:2154 NONE km/km2', 'EPSG:2154', 'NONE', KILOMETRES, SQUARE_KILOMETRES))
    for label, project_crs, ellipsoid, distance_unit, area_unit in projects:
        project.clear()
        project.setCrs(QgsCoordinateReferenceSystem(project_crs))
        project.setEllipsoid(ellipsoid)
        project.setDistanceUnits(distance_unit)
        project.setAreaUnits(area_unit)
        before = (project.ellipsoid(), project.distanceUnits(), project.areaUnits(), project.crs().authid())
        reference = {'polygon': make_layer('polygon', 'EPSG:2154', project), 'line': make_layer('line', 'EPSG:2154', project)}
        for layer_crs in ('EPSG:4326', 'EPSG:2154', 'EPSG:3857'):
            layers = {'polygon': make_layer('polygon', layer_crs, project),
                      'line': make_layer('line', layer_crs, project)}
            moved = layer_crs != 'EPSG:2154'  # in degrees or Web Mercator: planar functions reproject first
            for name, kind, expression, measure, threshold in CASES:
                layer = layers[kind]
                expected = sorted(key for key, value in truth(layer, measure).items() if value >= threshold)
                got, result = run(tools, project, layer, expression)
                ROWS.append((label, layer_crs, name, len(expected), got if isinstance(got, str) else len(got),
                             result.get('measures', {}).get('unit', '')))
                check(f'[{label}] layer {layer_crs}: {name} keeps {expected} (got {got})', got == expected)
                check(f'[{label}] layer {layer_crs}: {name} says its unit and does not reproject',
                      'metres' in result.get('measures', {}).get('unit', '')
                      and 'reprojected' not in result.get('measures', {}))
            for name, kind, expression in PLANAR_CASES:
                expected = l93_truth(reference, name, kind)
                got, result = run(tools, project, layers[kind], expression)
                said = result.get('measures', {})
                ROWS.append((label, layer_crs, name, len(expected), got if isinstance(got, str) else len(got),
                             said.get('reprojected', [{}])[0].get('to', 'as it is') if said else ''))
                check(f'[{label}] layer {layer_crs}: {name} is in metres: keeps {expected} (got {got})', got == expected)
                check(f'[{label}] layer {layer_crs}: {name} says {"which CRS it went to" if moved else "its unit"}',
                      bool(said.get('reprojected')) if moved else ('metres' in said.get('unit', '')
                                                                  and not said.get('reprojected')))
            for item in layers.values():
                project.removeMapLayer(item.id())
        for item in reference.values():
            project.removeMapLayer(item.id())
        after = (project.ellipsoid(), project.distanceUnits(), project.areaUnits(), project.crs().authid())
        check(f'[{label}] the settings of the project are left as they were', before == after)
    others(project)
    kept_as_it_is(project)
    kept_when_the_threshold_is_the_factor(project)
    distances(project)
    print('\nTABLE (project | layer CRS | case | expected | got | unit, or CRS gone to)')
    for row in ROWS:
        print('ROW ' + ' | '.join(str(item) for item in row))
    print(f'{len(ROWS)} runs, {len(FAILURES)} failed', flush=True)
    if FAILURES and not REPORT:
        raise AssertionError(f'{len(FAILURES)} checks failed')
    print('All measure checks passed' if not FAILURES else 'Report only', flush=True)


try:
    main()
except Exception:
    traceback.print_exc()
    os._exit(1)
os._exit(0)
