"""Every Processing algorithm a skill names is one the agent can run, in a real QGIS (28/12/2026).

By id (``native:buffer``) in a SKILL.md or its evals.json: ``describe_algorithm``, the way the agent takes. By words,
where a skill says to search for it (``find_algorithms (overlap analysis)``): ``find_algorithms`` with those words
gives the algorithm meant, in an English QGIS and in a French one, whose names and tags are translated.

docker run --rm -v "$PWD":/src:ro -e QT_QPA_PLATFORM=offscreen qgis/qgis:ltr python3 /src/tests/qgis_headless/check_skill_algorithms.py
"""
import os
import re
import subprocess
import sys
import tempfile
import types
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(os.environ.get('FM_REPO', '/src'))
package = types.ModuleType('filter_mate')
package.__path__ = [str(ROOT)]
sys.modules['filter_mate'] = package
work = Path(tempfile.mkdtemp(prefix='fm-skill-algorithms-'))
os.environ['QGIS_CUSTOM_CONFIG_PATH'] = str(work / 'profile')
os.environ['FILTERMATE_LOG_DIR'] = str(work / 'logs')
LANG = os.environ.get('FM_QGIS_LANGUAGE', 'en')

from qgis.core import (Qgis, QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer, QgsProcessingModelAlgorithm, QgsProcessingModelChildAlgorithm,
                       QgsProcessingModelChildParameterSource, QgsProcessingModelOutput,
                       QgsProcessingModelParameter, QgsProcessingParameterFeatureSource)
from qgis.PyQt.QtCore import QTranslator

app = QgsApplication([], False)
translator = QTranslator()
if LANG != 'en':
    assert translator.load(f'/usr/share/qgis/i18n/qgis_{LANG}.qm'), 'no translation of QGIS in this image'
    app.installTranslator(translator)
app.initQgis()
sys.path.append('/usr/share/qgis/python/plugins')
from processing.core.Processing import Processing
Processing.initialize()
registry = QgsApplication.processingRegistry()
if registry.providerById('pdal') is None:  # QGIS adds it with its window, Processing alone does not
    try:
        from qgis.analysis import QgsPdalAlgorithms
        registry.addProvider(QgsPdalAlgorithms())
    except ImportError:
        pass
from filter_mate.processing.provider import FilterMateProcessingProvider
provider = FilterMateProcessingProvider()
registry.addProvider(provider)

from filter_mate.adapters.public_api.processing_tools import describe_algorithm, find_algorithms, run_algorithm
from filter_mate.core.agent.skills import SKILLS

failures = []


def check(label, condition, detail=''):
    print(('PASS ' if condition else 'FAIL ') + f'[{LANG}] ' + label + ('' if condition else f' | {detail}'), flush=True)
    if not condition:
        failures.append(label)


def add_model():
    """A model of the user, for the skill that says to search them with « model »."""
    model = QgsProcessingModelAlgorithm('zone around', 'mine')
    model.addModelParameter(QgsProcessingParameterFeatureSource('LAYER', 'Layer'), QgsProcessingModelParameter('LAYER'))
    child = QgsProcessingModelChildAlgorithm('native:buffer')
    child.setChildId('buffer')
    child.addParameterSources('INPUT', [QgsProcessingModelChildParameterSource.fromModelParameter('LAYER')])
    child.addParameterSources('DISTANCE', [QgsProcessingModelChildParameterSource.fromStaticValue(10)])
    output = QgsProcessingModelOutput('OUTPUT', 'Zone')
    output.setChildOutputName('OUTPUT')
    child.setModelOutputs({'OUTPUT': output})
    model.addChildAlgorithm(child)
    model.updateDestinationParameters()
    model.setSourceFilePath(str(work / 'zone.model3'))
    assert registry.providerById('model').addAlgorithm(model.create())


add_model()
print(f'INFO QGIS {Qgis.version()} [{LANG}] providers: ' + ' '.join(sorted(p.id() for p in registry.providers())))

# --- by id -----------------------------------------------------------------------------------------------------------
ID = re.compile(r'\b(?:native|qgis|gdal|grass7?|pdal|3d|saga(?:ng)?|model|script|project|filtermate):'
                r'[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*')
REFUSED = ('native:exportlayersinformation',)  # the trap case of processing-diagnostics
folders = sorted(path.parent for path in (ROOT / 'skills').glob('*/SKILL.md'))
check('every folder of skills/ is a skill the agent knows', all(f.name in SKILLS for f in folders),
      [f.name for f in folders if f.name not in SKILLS])
ids = {}
for folder in folders:
    text = (folder / 'SKILL.md').read_text(encoding='utf-8')
    evals = folder / 'evals.json'
    if evals.exists():
        text += evals.read_text(encoding='utf-8')
    for algorithm in sorted(set(ID.findall(text))):
        ids.setdefault(algorithm, []).append(folder.name)
for algorithm, names in sorted(ids.items()):
    if algorithm in REFUSED:  # named by a skill to say that it cannot be run
        try:
            describe_algorithm(algorithm)
            check(f'id {names}: {algorithm} is refused, as its case says', False, 'it can be run')
        except ValueError as exc:
            check(f'id {names}: {algorithm} is refused, as its case says', 'cannot be run' in str(exc), exc)
        continue
    try:
        described = describe_algorithm(algorithm)
        problem = ''
    except ValueError as exc:
        described, problem = None, str(exc)
    for name in names:
        check(f'id {name}: {algorithm}', described is not None, problem)
print(f'INFO [{LANG}] {len(ids)} ids in {len(folders)} skills: ' + ' '.join(sorted(ids)))

# --- by words ----------------------------------------------------------------------------------------------------------
# What the words are meant to give, one of them at least
MEANT = {
    'bridge': ('grass:v.net.bridge', 'grass7:v.net.bridge'),
    'buffer': ('native:buffer',), 'centroid': ('native:centroids',), 'check validity': ('native:checkvalidity', 'qgis:checkvalidity'),
    'clip': ('native:clip',), 'components': ('grass:v.net.components', 'grass7:v.net.components'),
    'count points in polygon': ('native:countpointsinpolygon',), 'create grid': ('native:creategrid',),
    'dbscan': ('native:dbscanclustering',), 'difference': ('native:difference',), 'dissolve': ('native:dissolve',),
    'duplicates by attribute': ('native:removeduplicatesbyattribute',),
    'delete duplicate geometries': ('native:deleteduplicategeometries',),
    'extract by expression': ('native:extractbyexpression',), 'field calculator': ('native:fieldcalculator',),
    'heatmap': ('qgis:heatmapkerneldensityestimation', 'native:heatmapkerneldensityestimation'),
    'intersection': ('native:intersection',), 'join': ('native:joinattributestable',),
    'join attributes by location': ('native:joinattributesbylocation',),
    'join by location summary': ('native:joinbylocationsummary',),
    'join by nearest': ('native:joinbynearest',),
    'kmeans': ('native:kmeansclustering',),
    'network': ('native:shortestpathpointtopoint',),
    'vector overlaps': ('native:calculatevectoroverlaps',),
    'reproject': ('native:reprojectlayer',), 'service area': ('native:serviceareafrompoint',),
    'shortest path': ('native:shortestpathpointtopoint',), 'slope': ('native:slope',),
    'spanningtree': ('grass:v.net.spanningtree', 'grass7:v.net.spanningtree'),
    'statistics by categories': ('qgis:statisticsbycategories', 'native:statisticsbycategories'),
    'steiner': ('grass:v.net.steiner', 'grass7:v.net.steiner'), 'union': ('native:union',),
    'zonal statistics': ('native:zonalstatisticsfb',), 'model': ('model',),
    'GDAL': ('gdal',), 'GRASS': ('grass', 'grass7'), 'SAGA': ('saga', 'sagang'), 'PDAL': ('pdal',),
}
# How the skills cite an algorithm by words. Each pattern gives a list of them.
PATTERNS = (
    r'find_algorithms(?:: | \(| ")([^():".]+)',
    r'find_algorithms with English words \(([^)]+)\)',
    r'find_algorithms with query (model)\b',
    r'find_algorithms for installed (.+?) operations',
    r'terms such as (.+?)(?: for the| to discover|\.)',
    r'[Ss]earch a provider name \(([^)]+)\)',
    r'[Dd]iscover (?:an appropriate )?([a-z/ ]+?) algorithms?\b',
    r'discover an appropriate ([a-z/]+) algorithm',
    r'(delete duplicate geometries) answers',
)


def cited(body):
    flat = ' '.join(body.split())
    found = []
    for pattern in PATTERNS:
        for match in re.findall(pattern, flat):
            match = re.split(r', which| when ', match)[0]
            for part in re.split(r'[;,/]| or | and ', match):
                part = re.sub(r'^\s*(?:or|then)\s+', '', part).strip().strip('"')
                if part and part not in found:
                    found.append(part)
    return found


# What the patterns also take of the prose around a citation: not words to search
PROSE = {'run on the layer alone', 'layer_statistics has no median', 'its mean is not one', 'open data', 'WFS', 'CKAN',
         'STAC', 'never connection information', 'internal addresses'}
words = {}
for name in (folder.name for folder in folders):
    for phrase in (p for p in cited(SKILLS[name].body) if p not in PROSE):
        words.setdefault(phrase, []).append(name)
for phrase, names in sorted(words.items()):
    meant = MEANT.get(phrase)
    answer = find_algorithms(phrase, 50)
    given = [row['id'] for row in answer['algorithms']]
    if phrase in ('GDAL', 'GRASS', 'SAGA', 'PDAL', 'model'):
        prefixes = meant
        if not any(registry.providerById(prefix) for prefix in prefixes):
            print(f'INFO [{LANG}] provider {phrase} not installed in this image ({", ".join(names)})')
            continue
        good = any(item.split(':')[0] in prefixes for item in given)
    else:
        good = bool(meant) and any(item in given for item in meant)
    for name in names:
        check(f'words {name}: « {phrase} »', good,
              f'meant {meant}, total {answer["total"]}: {given[:6]}' if meant else 'no expected algorithm in the bench')
print(f'INFO [{LANG}] {len(words)} searches: ' + ' | '.join(sorted(words)))

# --- the sums per larger area that « indicators » now takes from the statistics by categories -------------------------
communes = QgsVectorLayer('Polygon?crs=EPSG:2154&field=district:string&field=people:integer', 'communes', 'memory')
rows = []
for district, people in (('N', 10), ('N', 30), ('S', 5)):
    feature = QgsFeature(communes.fields())
    feature.setGeometry(QgsGeometry.fromWkt('POLYGON((0 0,1 0,1 1,0 1,0 0))'))
    feature.setAttributes([district, people])
    rows.append(feature)
communes.dataProvider().addFeatures(rows)
QgsProject.instance().addMapLayer(communes)
found = find_algorithms('statistics by categories')['algorithms']
try:
    answer = run_algorithm(found[0]['id'], {'INPUT': communes.id(), 'VALUES_FIELD_NAME': 'people',
                                           'CATEGORIES_FIELD_NAME': ['district']})
    table = QgsProject.instance().mapLayer(answer['layers'][0]['layer_id'])
    sums = {f['district']: f['sum'] for f in table.getFeatures()}
    check('indicators: the sums per larger area', sums == {'N': 40, 'S': 5}, sums)
except (IndexError, KeyError, ValueError) as exc:
    check('indicators: the sums per larger area', False, exc)

print(f'INFO [{LANG}] {len(failures)} failed')
sys.stdout.flush()
code = 1 if failures else 0
if LANG == 'en' and Path('/usr/share/qgis/i18n/qgis_fr.qm').exists():
    code = subprocess.call([sys.executable, __file__], env=dict(os.environ, FM_QGIS_LANGUAGE='fr')) or code
os._exit(code)
