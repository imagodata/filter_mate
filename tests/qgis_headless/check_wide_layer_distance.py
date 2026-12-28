"""A distance around features of a layer in degrees wider than a UTM zone, measured on the ellipsoid.

Run with the Python of an official QGIS image:
    QT_QPA_PLATFORM=offscreen python3 tests/qgis_headless/check_wide_layer_distance.py

27/12/2026: around a feature of a layer of Europe, 100 m were drawn in EPSG:3857: 71 m on the ground at 45°, 50 m at
60°. What it holds, with the PROJ of QGIS (tests/unit/core/geometry/test_metric_crs_for.py has a stub of it):

- 100 m around a feature are 100 m on the ground (within 2 %) from 60° S to 78° N, for points, small shapes, a feature
  beside the 180th meridian, and a few features near each other;
- features far apart are drawn where their metres are the closest, and an edge a zone would bend stays in EPSG:3857: the
  metres are said approximate, with the figures measured here;
- so are the metres of a CRS in feet;
- a layer narrower than 12° is drawn where it was, whatever is chosen in it: the line « NARROW » is the same before and
  after the change (compare the two logs).
"""
import hashlib
import json
import math
import os
from pathlib import Path
import random
import sys
import tempfile
import types

ROOT = Path(os.environ.get('FM_REPO') or Path(__file__).resolve().parents[2])
WORK = Path(tempfile.mkdtemp(prefix='fm-wide-layer-'))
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
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsDistanceArea, QgsFeature,
    QgsGeometry, QgsPointXY, QgsProject, QgsRectangle, QgsVectorLayer,
)

app = QgsApplication([], False, str(WORK / 'profile'))
app.initQgis()
from filter_mate.core.geometry import crs_utils  # noqa: E402

DEGREES = QgsCoordinateReferenceSystem('EPSG:4326')
ASKED = 100.0
results = []


def check(label, condition, detail=''):
    results.append(bool(condition))
    print(('PASS ' if condition else 'FAIL ') + label + (f': {detail}' if detail != '' else ''), flush=True)


def layer_of(kind, shapes, crs='EPSG:4326'):
    layer = QgsVectorLayer(f'{kind}?crs={crs}', 'layer', 'memory')
    features = []
    for shape in shapes:
        feature = QgsFeature()
        feature.setGeometry(shape)
        features.append(feature)
    layer.dataProvider().addFeatures(features)
    layer.updateExtents()
    return layer


def drawn_in(layer, shapes, distance=ASKED):
    return crs_utils.metric_crs_for(layer.crs(), layer, shapes, distance)


def ground(point, crs, source=DEGREES):
    """The least and the most metres, on the ellipsoid, of ASKED drawn in ``crs`` around a point, in 16 directions."""
    there = QgsCoordinateTransform(source, crs, QgsProject.instance())
    back = QgsCoordinateTransform(crs, DEGREES, QgsProject.instance())
    centre = there.transform(point)
    measure = QgsDistanceArea()
    measure.setSourceCrs(DEGREES, QgsProject.instance().transformContext())
    measure.setEllipsoid('EPSG:7030')
    start = back.transform(centre)
    found = [measure.measureLine(start, back.transform(QgsPointXY(
        centre.x() + ASKED * math.cos(step * math.pi / 8), centre.y() + ASKED * math.sin(step * math.pi / 8))))
        for step in range(16)]
    return min(found), max(found)


def at(longitude, latitude):
    return QgsGeometry.fromPointXY(QgsPointXY(longitude, latitude))


def box(west, south, side):
    """A small square: its edges are far below what a zone bends by a metre."""
    return QgsGeometry.fromRect(QgsRectangle(west, south, west + side, south + side))


def right(label, layer, shape):
    crs = drawn_in(layer, [shape])
    least, most = ground(shape.centroid().asPoint(), crs, layer.crs())
    check(f'{label}: {ASKED:.0f} m asked are {ASKED:.0f} m on the ground', abs(least - ASKED) < 2 and abs(most - ASKED) < 2,
          f'{least:.1f} to {most:.1f} m, in {crs.authid()}')


europe = [at(-9, 38), at(30, 70)]
for latitude in (0, 36, 45, 60, 78, -34, -60):
    points = [at(2.35, latitude)]
    right(f'a point at {latitude}°, in a layer of 39°', layer_of('Point', europe + points), points[0])
right('a quarter of a town at 45°', layer_of('Polygon', [box(-9, 38, .01), box(30, 60, .01), box(5, 45, .01)]),
      box(5, 45, .01))
right('a quarter of a town at 60°', layer_of('Polygon', [box(-9, 38, .01), box(30, 60, .01), box(5, 60, .01)]),
      box(5, 60, .01))
right('beside the 180th meridian', layer_of('Point', [at(-179.9, -17), at(179.9, -17)]), at(179.9, -17))
right('in degrees of RGF93', layer_of('Point', europe + [at(3, 45)], 'EPSG:4171'), at(3, 45))

wide = layer_of('Point', europe)
near = [at(4.8, 45.7), at(5.7, 45.2), at(4.4, 45.4)]  # Lyon, Grenoble, Saint-Étienne
crs = drawn_in(wide, near)
figures = [ground(shape.asPoint(), crs) for shape in near]
check('three towns near each other: 100 m each', all(abs(value - ASKED) < 2 for pair in figures for value in pair),
      (crs.authid(), [f'{least:.1f}-{most:.1f}' for least, most in figures]))

# What is told of the metres is what is measured
for name, far in (('Lisbon and Saint Petersburg', [at(-9, 38), at(30, 60)]), ('Helsinki and Auckland', [at(25, 60), at(175, -37)])):
    crs = drawn_in(layer_of('Point', far), far)
    told = crs_utils.approximate_ground(crs, crs_utils.extent_of(far), DEGREES) if hasattr(crs_utils, 'approximate_ground') else None
    figures = [value for shape in far for value in ground(shape.asPoint(), crs)]
    check(f'{name} together: the metres are said approximate, with their range', told is not None
          and abs(told[0] * ASKED - min(figures)) < 3 and told[1] * ASKED > max(figures) - 1,
          (crs.authid(), told, [round(value, 1) for value in figures]))
feet = QgsCoordinateReferenceSystem('EPSG:2225')  # California, in US survey feet: a PostgreSQL layer in it is measured in it
told = crs_utils.approximate_ground(feet, QgsRectangle(-123, 39, -121, 41), DEGREES) if hasattr(
    crs_utils, 'approximate_ground') else None
check('a distance drawn in feet is said so', told is not None and all(abs(value - .3048) < .001 for value in told), told)
border = QgsGeometry.fromWkt('POLYGON((-123 49, -95 49, -95 40, -123 40, -123 49))')
crs = drawn_in(layer_of('Polygon', [border]), [border])
middle = QgsGeometry.fromPointXY(QgsPointXY(-109, 49))


def moved(target):
    """How far the middle of the 49th parallel between Canada and the USA is from the edge drawn in ``target``."""
    there = QgsCoordinateTransform(DEGREES, target, QgsProject.instance())
    edge, point = QgsGeometry(border), QgsGeometry(middle)
    edge.transform(there)
    point.transform(there)
    return QgsGeometry(edge.constGet().boundary()).distance(point)


zone = crs_utils.get_optimal_metric_crs(geometry=middle, source_crs=DEGREES)
check('an edge of 28° stays where it is straight', crs.authid() == 'EPSG:3857' and moved(crs) < 1,
      f'{crs.authid()}: {moved(crs):.1f} m; {zone.authid()} would move it by {moved(zone) / 1000:.0f} km')
check('without a distance, nothing is drawn in a zone', drawn_in(wide, near, 0).authid() == 'EPSG:3857')
check('all the points of a town of a wide layer, by a distance of an expression', drawn_in(
    wide, near[:1], 1.0).authid() == 'EPSG:32631', drawn_in(wide, near[:1], 1.0).authid())

# The layers narrower than a zone and its neighbours: the CRS and the metres, to the millimetre
rng, lines, kept = random.Random(27), [], True
for _ in range(400):
    west, south, wide_by = rng.uniform(-179, 165), rng.uniform(-80, 80), rng.uniform(.001, 12)
    corners = [at(west, south), at(west + wide_by, min(south + rng.uniform(0, 8), 84))]
    layer = layer_of('Point', corners)
    crs, whole = drawn_in(layer, corners[:1]), crs_utils.metric_crs_for(layer.crs(), layer)
    kept = kept and crs.authid() == whole.authid()
    least, most = ground(corners[0].asPoint(), crs)
    lines.append(f'{crs.authid()} {least:.3f} {most:.3f}')
check('400 layers narrower than 12°: the choice changes nothing', kept)
print('NARROW', hashlib.sha256('\n'.join(lines).encode()).hexdigest()[:16], lines[:3], flush=True)
for authid in ('EPSG:2154', 'EPSG:3857', 'EPSG:32631'):
    check(f'{authid} is in metres: the distance is drawn in it',
          crs_utils.metric_crs_for(QgsCoordinateReferenceSystem(authid), wide) is None)

print(json.dumps({'qgis': Qgis.QGIS_VERSION, 'passed': sum(results), 'of': len(results)}), flush=True)
sys.stdout.flush()
os._exit(0 if results and all(results) else 1)
