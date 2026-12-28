"""The skills of 27/12/2026 (local authority services, mobility, farming and forestry, geocoding) in a real QGIS.

Every algorithm a skill names is one a model may run, every tool a tool of the chat, and the chains the skills give
are run as the agent runs them (``run_algorithm``) on small layers.

docker run --rm -v "$PWD":/src:ro -e QT_QPA_PLATFORM=offscreen qgis/qgis:ltr python3 /src/tests/qgis_headless/check_trade_skills.py
"""
import gzip
import os
import re
import sys
import tempfile
import types
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True
package = types.ModuleType('filter_mate')
package.__path__ = [os.environ.get('FM_REPO', '/src')]
sys.modules['filter_mate'] = package
work = Path(tempfile.mkdtemp(prefix='fm-trade-skills-'))
os.environ['QGIS_CUSTOM_CONFIG_PATH'] = str(work / 'profile')
os.environ['FILTERMATE_LOG_DIR'] = str(work / 'logs')

from qgis.core import Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer

app = QgsApplication([], False)
app.initQgis()
sys.path.append('/usr/share/qgis/python/plugins')
from processing.core.Processing import Processing
Processing.initialize()

from filter_mate.adapters.public_api import project_control
from filter_mate.adapters.public_api.processing_tools import describe_algorithm, run_algorithm
from filter_mate.core.agent.skills import SKILLS
from filter_mate.core.agent.tool_catalog import chat_tools

SKILL_NAMES = ('local-government', 'mobility', 'farming-forestry', 'geocoding')
failures = []


def check(label, condition, detail=''):
    print(('PASS ' if condition else 'FAIL ') + label + ('' if condition else f' | {detail}'), flush=True)
    if not condition:
        failures.append(label)


def memory(name, uri, rows, fields=()):
    layer = QgsVectorLayer(uri, name, 'memory')
    features = []
    for wkt, values in rows:
        feature = QgsFeature(layer.fields())
        if wkt:
            feature.setGeometry(QgsGeometry.fromWkt(wkt))
        feature.setAttributes(list(values))
        features.append(feature)
    layer.dataProvider().addFeatures(features)
    layer.updateExtents()
    QgsProject.instance().addMapLayer(layer)
    return layer


def run(label, algorithm, parameters):
    try:
        answer = run_algorithm(algorithm, parameters)
    except Exception as exc:  # noqa: BLE001 - the bench reports it
        check(label, False, str(exc)[:200])
        return []
    check(label, bool(answer['layers']), answer)
    return [QgsProject.instance().mapLayer(row['layer_id']) for row in answer['layers']]


def square(x, y, side):
    return f'POLYGON(({x} {y},{x + side} {y},{x + side} {y + side},{x} {y + side},{x} {y}))'


print('INFO QGIS ' + Qgis.version())

# --- what the four skills name ------------------------------------------------------------------------------------
tools = {tool.name for tool in chat_tools()}
named = set()
for name in SKILL_NAMES:
    skill = SKILLS[name]
    check(f'{name}: every declared tool is a tool of the chat', set(skill.tools) <= tools, set(skill.tools) - tools)
    ids = sorted(set(re.findall(r'\b(?:native|qgis|gdal):[a-z0-9]+', skill.body)))
    named.update(ids)
    for algorithm in ids:
        try:
            describe_algorithm(algorithm)
            check(f'{name}: a model may run {algorithm}', True)
        except ValueError as exc:
            check(f'{name}: a model may run {algorithm}', False, exc)
print('INFO algorithms named: ' + ' '.join(sorted(named)))

# --- local authority services -------------------------------------------------------------------------------------
schools = memory('schools', 'Point?crs=EPSG:2154&field=nom:string', [('POINT(100 100)', ['A']), ('POINT(250 100)', ['B'])])
homes = memory('homes', 'Point?crs=EPSG:2154&field=id:integer', [('POINT(120 100)', [1]), ('POINT(900 900)', [2])])
districts = memory('districts', 'Polygon?crs=EPSG:2154&field=quartier:string',
                   [(square(0, 0, 500), ['N']), (square(500, 0, 500), ['S'])])
roads = memory('roads', 'LineString?crs=EPSG:2154&field=nature:string', [('LINESTRING(100 100,900 100)', ['rue'])])
served = run('served area: a buffer merged', 'native:buffer', {'INPUT': schools.id(), 'DISTANCE': 300, 'DISSOLVE': True})
if served:
    check('served area: one area, not one per school', served[0].featureCount() == 1, served[0].featureCount())
    run('not served: a district without the area', 'native:difference', {'INPUT': districts.id(), 'OVERLAY': served[0].id()})
near = run('distance to the nearest facility', 'native:joinbynearest', {'INPUT': homes.id(), 'INPUT_2': schools.id(), 'NEIGHBORS': 1})
if near:
    check('distance field', sorted(round(f['distance']) for f in near[0].getFeatures())[0] == 20,
          [f['distance'] for f in near[0].getFeatures()])
cut = run('road cut at the limits', 'native:intersection', {'INPUT': roads.id(), 'OVERLAY': districts.id()})
if cut:
    check('each part in its district', sorted(round(f.geometry().length()) for f in cut[0].getFeatures()) == [400, 400],
          [f.geometry().length() for f in cut[0].getFeatures()])
run('facilities per district', 'native:countpointsinpolygon', {'POLYGONS': districts.id(), 'POINTS': schools.id()})
run('duplicate addresses on a copy', 'native:removeduplicatesbyattribute', {'INPUT': homes.id(), 'FIELDS': ['id']})

# --- mobility -----------------------------------------------------------------------------------------------------
baac = work / 'accidents.csv'
baac.write_text('Num_Acc;lat;long\n1;43,60;1,44\n2;43,61;1,45\n', encoding='utf-8')
feed = work / 'gtfs.zip'
with zipfile.ZipFile(feed, 'w') as archive:
    archive.writestr('stops.txt', 'stop_id,stop_name,stop_lat,stop_lon\ns1,A,43.6,1.44\n')
try:
    project_control.add_layer(str(feed))
    check('mobility: add_layer does not read a GTFS zip', False, 'it opened')
except ValueError as exc:
    check('mobility: add_layer does not read a GTFS zip', True, exc)
stops = work / 'stops.csv'
stops.write_text('stop_id,stop_name,stop_lat,stop_lon\ns1,A,43.6,1.44\n', encoding='utf-8')
table = QgsProject.instance().mapLayer(project_control.add_layer(str(stops))['layer_id'])
points = run('stops renamed to .csv become points', 'native:createpointslayerfromtable',
             {'INPUT': table.id(), 'XFIELD': 'stop_lon', 'YFIELD': 'stop_lat', 'TARGET_CRS': 'EPSG:4326'})
if points:
    at = next(points[0].getFeatures()).geometry().asPoint()
    check('the stop is where its columns say', abs(at.x() - 1.44) < 1e-6 and abs(at.y() - 43.6) < 1e-6, at)
accidents = QgsProject.instance().mapLayer(project_control.add_layer(str(baac))['layer_id'])
numbers = run('decimal comma: latitude', 'native:fieldcalculator',
              {'INPUT': accidents.id(), 'FIELD_NAME': 'lat_n', 'FIELD_TYPE': 0, 'FORMULA': 'to_real(replace("lat", \',\', \'.\'))'})
if numbers:
    numbers = run('decimal comma: longitude', 'native:fieldcalculator',
                  {'INPUT': numbers[0].id(), 'FIELD_NAME': 'long_n', 'FIELD_TYPE': 0,
                   'FORMULA': 'to_real(replace("long", \',\', \'.\'))'})
if numbers:
    placed = run('accidents as points', 'native:createpointslayerfromtable',
                 {'INPUT': numbers[0].id(), 'XFIELD': 'long_n', 'YFIELD': 'lat_n', 'TARGET_CRS': 'EPSG:4326'})
    if placed:
        xs = sorted(round(f.geometry().asPoint().x(), 2) for f in placed[0].getFeatures())
        check('accidents placed', xs == [1.44, 1.45], xs)
heat = run('heat map of accidents', 'qgis:heatmapkerneldensityestimation',
    {'INPUT': memory('crashes', 'Point?crs=EPSG:2154&field=a:integer', [('POINT(0 0)', [1]), ('POINT(100 100)', [2])]).id(),
     'RADIUS': 200, 'PIXEL_SIZE': 20})

# --- farming and forestry -----------------------------------------------------------------------------------------
fields = memory('fields', 'Polygon?crs=EPSG:2154&field=culture:string', [(square(0, 0, 200), ['BTH'])])
water = memory('water', 'LineString?crs=EPSG:2154&field=n:string', [('LINESTRING(0 -10,200 -10)', ['r'])])
houses = memory('houses', 'Point?crs=EPSG:2154&field=n:string', [('POINT(300 100)', ['h'])])
strips = run('spreading: a band along water', 'native:buffer', {'INPUT': water.id(), 'DISTANCE': 35, 'DISSOLVE': True})
around = run('spreading: around dwellings', 'native:buffer', {'INPUT': houses.id(), 'DISTANCE': 150, 'DISSOLVE': True})
if strips and around:
    merged = run('spreading: the areas together', 'native:mergevectorlayers', {'LAYERS': [strips[0].id(), around[0].id()]})
    if merged:
        one = run('spreading: merged', 'native:dissolve', {'INPUT': merged[0].id()})
        if one:
            left = run('spreading: what is left', 'native:difference', {'INPUT': fields.id(), 'OVERLAY': one[0].id()})
            if left:
                area = sum(f.geometry().area() for f in left[0].getFeatures())
                check('the area left is under the field and above half of it', 20000 < area < 40000, area)
run('change between two years', 'native:intersection', {'INPUT': fields.id(), 'OVERLAY': fields.id()})
run('clip to a zone', 'native:clip', {'INPUT': fields.id(), 'OVERLAY': memory(
    'zone', 'Polygon?crs=EPSG:2154&field=z:string', [(square(0, 0, 100), ['z'])]).id()})
if heat:
    slope = run('slope', 'native:slope', {'INPUT': heat[0].id()})
    run('aspect', 'native:aspect', {'INPUT': heat[0].id()})
    if slope:
        run('mean per parcel', 'native:zonalstatisticsfb', {'INPUT': fields.id(), 'INPUT_RASTER': slope[0].id()})
else:
    check('a raster to take the slope of', False, 'the heat map was not made')

# --- geocoding ----------------------------------------------------------------------------------------------------
base_csv = work / 'ban.csv'
base_csv.write_text('numero;nom_voie;code_insee;lon;lat\n1;Rue de la Paix;31555;1.44;43.6\n'
                    '3;Allée des Érables;31555;1.45;43.61\n', encoding='utf-8')
packed = work / 'ban.csv.gz'
packed.write_bytes(gzip.compress(base_csv.read_bytes()))
try:
    project_control.add_layer(str(packed))
    check('geocoding: a .csv.gz of the disk is not read', False, 'it opened')
except ValueError as exc:
    check('geocoding: a .csv.gz of the disk is not read', True, exc)
mine_csv = work / 'clients.csv'
mine_csv.write_text('nom;numero;nom_voie;code_insee\nA;1;rue de la paix;31555\nB;3;allee des erables;31555\n'
                    'C;9;rue inconnue;31555\n', encoding='utf-8')
base = QgsProject.instance().mapLayer(project_control.add_layer(str(base_csv))['layer_id'])
mine = QgsProject.instance().mapLayer(project_control.add_layer(str(mine_csv))['layer_id'])
expression = re.search(r'(trim\(replace\(.*\)\))\.\n', SKILLS['geocoding'].body).group(1)
key = f'concat("code_insee", \' \', "numero", \' \', {expression})'


def keyed(layer, label):
    made = run(label, 'native:fieldcalculator', {'INPUT': layer.id(), 'FIELD_NAME': 'cle', 'FIELD_TYPE': 2,
                                                 'FIELD_LENGTH': 200, 'FORMULA': key})
    return made[0] if made else None


keyed_base, keyed_mine = keyed(base, 'key on the base'), keyed(mine, 'key on the table')
if keyed_base and keyed_mine:
    keys = sorted(f['cle'] for f in keyed_mine.getFeatures())
    check('the expression of the skill makes plain keys', keys == ['31555 1 rue de la paix', '31555 3 allee des erables',
                                                                   '31555 9 rue inconnue'], keys)
    joined = run('join, found and not found', 'native:joinattributestable',
                 {'INPUT': keyed_mine.id(), 'FIELD': 'cle', 'INPUT_2': keyed_base.id(), 'FIELD_2': 'cle', 'METHOD': 1,
                  'DISCARD_NONMATCHING': True, 'NON_MATCHING': True})
    if joined:
        counts = [layer.featureCount() for layer in joined]
        check('two found, one not found', counts == [2, 1], counts)
        found = run('points from the columns of the base', 'native:createpointslayerfromtable',
                    {'INPUT': joined[0].id(), 'XFIELD': 'lon', 'YFIELD': 'lat', 'TARGET_CRS': 'EPSG:4326'})
        if found:
            check('the points are those of the base', sorted(round(f.geometry().asPoint().x(), 2)
                                                            for f in found[0].getFeatures()) == [1.44, 1.45], found[0].name())
# a base that is a point layer: one point per matched row, rows with the same address too
pointbase = memory('base_points', 'Point?crs=EPSG:2154&field=cle:string', [('POINT(10 10)', ['k1']), ('POINT(20 20)', ['k2'])])
rows = memory('rows', 'None?field=cle:string&field=nom:string', [('', ['k1', 'a']), ('', ['k1', 'b'])])
both = run('point base: the base as INPUT', 'native:joinattributestable',
           {'INPUT': pointbase.id(), 'FIELD': 'cle', 'INPUT_2': rows.id(), 'FIELD_2': 'cle', 'METHOD': 0,
            'DISCARD_NONMATCHING': True})
if both:
    check('one point per row', both[0].featureCount() == 2 and both[0].isSpatial(), both[0].featureCount())
# points to addresses
lost = memory('to_name', 'Point?crs=EPSG:4326&field=i:integer', [('POINT(1.4401 43.6)', [1]), ('POINT(5 45)', [2])])
addresses = memory('addresses', 'Point?crs=EPSG:4326&field=adr:string', [('POINT(1.44 43.6)', ['1 rue de la Paix'])])
a = run('reverse: points in metres', 'native:reprojectlayer', {'INPUT': lost.id(), 'TARGET_CRS': 'EPSG:2154'})
b = run('reverse: addresses in metres', 'native:reprojectlayer', {'INPUT': addresses.id(), 'TARGET_CRS': 'EPSG:2154'})
if a and b:
    named_points = run('reverse: nearest address', 'native:joinbynearest',
                       {'INPUT': a[0].id(), 'INPUT_2': b[0].id(), 'NEIGHBORS': 1, 'MAX_DISTANCE': 100})
    if named_points:
        answers = {f['i']: (f['adr'], f['distance']) for f in named_points[0].getFeatures()}
        check('reverse: near gets its address with a distance', answers.get(1, ('', 0))[0] == '1 rue de la Paix'
              and 5 < answers[1][1] < 15, answers)
        check('reverse: far keeps none', not (answers.get(2, (None, None))[0] or ''), answers)

print(f'INFO {len(failures)} failed')
sys.stdout.flush()
os._exit(1 if failures else 0)
