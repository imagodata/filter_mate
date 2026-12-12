"""Registered providers, native/nested models, controlled disk storage and the native model designer.

docker run --rm -v "$PWD":/src:ro -e QT_QPA_PLATFORM=offscreen -e FM_DURABLE_DIR=/var/tmp \
    qgis/qgis:ltr python3 /src/tests/qgis_headless/check_agent_processing.py
"""
import os
import shutil
import sys
import tempfile
import traceback
import types
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.dont_write_bytecode = True
package = types.ModuleType('filter_mate')
package.__path__ = [os.environ.get('FM_REPO', '/src')]
sys.modules['filter_mate'] = package
# FM_DURABLE_DIR (outside TMPDIR): where a saved project is not in the temporary location QGIS knows.
work = Path(tempfile.mkdtemp(prefix='fm-processing-check-', dir=os.environ.get('FM_DURABLE_DIR') or None))
os.environ['FILTERMATE_LOG_DIR'] = str(work / 'logs')

from qgis.core import (Qgis, QgsApplication, QgsFeature, QgsFeatureSink, QgsGeometry, QgsPointXY,
                       QgsProcessingAlgorithm, QgsProcessingParameterFeatureSink, QgsProcessingParameterFeatureSource, QgsProcessingProvider,
                       QgsProcessingUtils, QgsProject, QgsRasterLayer, QgsVectorLayer)
from qgis.PyQt.QtWidgets import QMainWindow
from osgeo import gdal

app = QgsApplication([], False)
app.initQgis()
sys.path.append('/usr/share/qgis/python/plugins')
from processing.core.Processing import Processing
Processing.initialize()


def check(label, condition):
    assert condition, label
    print('PASS ' + label, flush=True)


def refuses(function, *args, **kwargs):
    try:
        function(*args, **kwargs)
    except ValueError as exc:
        return str(exc)
    raise AssertionError('call should have been refused')


def library_check():
    import json
    from qgis.PyQt.QtCore import QTimer
    from qgis.PyQt.QtWidgets import QApplication, QComboBox, QDialogButtonBox
    from filter_mate.adapters.agent import reference_store, source_metadata
    from filter_mate.adapters.agent.processing_trace import attach_reference, for_layer, report_payload
    from filter_mate.adapters.agent.recipes_store import write_recipes
    from filter_mate.adapters.public_api.layouts import create_layout
    from filter_mate.adapters.public_api.processing_proposals import recipe_steps
    from filter_mate.adapters.public_api.processing_tools import run_algorithm
    from filter_mate.core.agent import library
    from filter_mate.core.agent.recipes import pair_made, remap
    from filter_mate.ui.controllers.agent_library import LibraryDialog, _store, _stored

    preset = next(item for item in library.BUILT_IN if item['id'] == 'territorial-study')
    origin = QgsProject()
    _store(origin, False, library.collection(preset))
    collection = library.read_collection(json.dumps(_stored(origin, False)[0]).encode('utf-8'))
    project = QgsProject.instance()
    assert _stored(project, False) == []
    _store(project, False, collection)
    check('a collection transfers between projects without machine-specific layer bindings',
          _stored(project, False) == [collection] and len(collection['recipe']['roles']) == 2)

    def polygons(title, polygons_wkt):
        layer = QgsVectorLayer('Polygon?crs=EPSG:2154', title, 'memory')
        features = []
        for wkt in polygons_wkt:
            feature = QgsFeature()
            feature.setGeometry(QgsGeometry.fromWkt(wkt))
            features.append(feature)
        layer.dataProvider().addFeatures(features)
        layer.updateExtents()
        project.addMapLayer(layer)
        return layer

    buildings = polygons('Buildings', ['POLYGON ((0 0,10 0,10 10,0 10,0 0))', 'POLYGON ((20 0,30 0,30 10,20 10,20 0))'])
    zoning = polygons('Zoning', ['POLYGON ((5 0,15 0,15 10,5 10,5 0))'])
    homonym = polygons('Buildings', ['POLYGON ((50 0,60 0,60 10,50 10,50 0))'])
    source_metadata.keep(buildings, [{'id': 'building-edition', 'title': 'Building reference'}])
    source_metadata.keep(zoning, [{'id': 'zoning-edition', 'title': 'Zoning reference'}])
    write_recipes([{'id': 'another-analysis', 'name': 'Saved analysis', 'steps': [
        {'tool': 'run_algorithm', 'arguments': {'algorithm_id': 'native:intersection'}, 'label': 'Intersection'}]}], project)
    dialog = LibraryDialog(SimpleNamespace(panel=QMainWindow(), _memory_generation=1))
    dialog.query.setText('saved analysis')
    check('the library indexes existing project recipes', dialog.rows.count() == 1 and not dialog.export.isEnabled())
    dialog._choose_draft()
    check('opening a saved recipe from the library goes to its review in the history', dialog.chosen == ('saved_recipe', 'another-analysis'))
    dialog.query.setText('zoning')
    check('the library exposes a searchable collection and its Processing dependency',
          dialog.rows.count() == 2 and 'native:intersection' in dialog.details.toPlainText() and dialog.recipe.isEnabled())

    def bind():
        picker = QApplication.activeModalWidget()
        for combo, layer in zip(picker.findChildren(QComboBox), (buildings, zoning)):
            combo.setCurrentIndex(combo.findData(layer.id()))
        buttons = picker.findChild(QDialogButtonBox)
        buttons.button(QDialogButtonBox.StandardButton.Ok).click()

    QTimer.singleShot(0, bind)
    dialog._choose_recipe()
    action, proposal = dialog.chosen
    check('binding a portable recipe selects the correct layers even when two share a name',
          action == 'recipe' and proposal['parameters']['INPUT'] == buildings.id()
          and proposal['parameters']['OVERLAY'] == zoning.id())
    dialog.deleteLater()
    result = run_algorithm(proposal['algorithm_id'], proposal['parameters'], record_trace=True)
    layer = project.mapLayer(result['layers'][0]['layer_id'])
    areas = [feature.geometry().area() for feature in layer.getFeatures()]
    check('the territorial recipe reproduces the reference intersection and records its trace',
          areas == [50.0] and for_layer(layer)['status'] == 'succeeded')
    observations = {item['rule']: item['observed'] for item in report_payload(for_layer(layer))['checks']}
    check('the trace measures the sum of polygon areas in square metres and counts identical geometries',
          observations['planar_area_m2'] == 50.0 and observations['duplicate_geometries'] == 0)
    steps = recipe_steps(proposal)
    bound = pair_made(steps[0]['made'], [{'id': layer.id(), 'name': layer.name()}])
    layout_arguments = remap(steps[1]['tool'], steps[1]['arguments'], bound, {})
    layout = create_layout(**layout_arguments)
    credits = project.layoutManager().layoutByName(layout['name']).itemById('filtermate-source-credits')
    check('the next reviewed step makes a map of the actual intersection layer',
          layout_arguments['layers'] == [layer.id()] and layout['name'] == proposal['layout_name'])
    check('the print layout records both source editions on the map',
          'building-edition' in credits.text() and 'zoning-edition' in credits.text())
    citation = reference_store.pin(project, collection['references'][0])
    attach_reference(for_layer(layer)['run_id'], citation, project)
    check('a project reference can be attached to a run and included in the exported evidence',
          reference_store.read(project) == [citation] and report_payload(for_layer(layer))['references'] == [citation])
    project.layoutManager().removeLayout(project.layoutManager().layoutByName(layout['name']))
    for item in (buildings, zoning, homonym, layer):
        project.removeMapLayer(item.id())


def imagery_check():
    import struct
    from osgeo import osr
    from filter_mate.adapters.agent import source_metadata
    from filter_mate.adapters.agent.processing_trace import for_layer
    from filter_mate.adapters.public_api.processing_proposals import prepare, reviewed
    from filter_mate.adapters.public_api.processing_tools import run_algorithm
    from filter_mate.core.agent.open_data import parse_stac_items
    from filter_mate.processing.provider import FilterMateProcessingProvider

    project = QgsProject.instance()
    registry = QgsApplication.processingRegistry()
    if registry.providerById('filtermate') is None:
        registry.addProvider(FilterMateProcessingProvider())
    crs = osr.SpatialReference()
    crs.ImportFromEPSG(2154)

    def raster(name, values):
        path = str(work / (name + '.tif'))
        dataset = gdal.GetDriverByName('GTiff').Create(path, 3, 1, 1, gdal.GDT_Float32)
        dataset.SetGeoTransform((700000, 10, 0, 6600000, 0, -10))
        dataset.SetProjection(crs.ExportToWkt())
        band = dataset.GetRasterBand(1)
        band.SetNoDataValue(-9999)
        band.WriteRaster(0, 0, 3, 1, struct.pack('fff', *values))
        band = dataset = None
        layer = QgsRasterLayer(path, name, 'gdal')
        assert layer.isValid()
        project.addMapLayer(layer)
        return layer

    red = raster('Red', (2, 0, -9999))
    nir = raster('NIR', (8, 0, 8))
    base = 'https://catalogue.example.org'
    assets = {key: {'href': f'{base}/{key}.tif', 'type': 'image/tiff',
                    'raster:bands': [{'scale': 1, 'offset': 0, 'spatial_resolution': 10}]}
              for key in ('red', 'nir')}
    scenes = parse_stac_items({'features': [{'id': 'example-scene', 'assets': assets,
                               'properties': {'earthsearch:boa_offset_applied': False}}]})
    source_metadata.remember('example', base, 'stac', scenes)
    for key, layer in (('red', red), ('nir', nir)):
        source_metadata.attach(layer, assets[key]['href'])
    plan = reviewed(prepare('filtermate:ndvi', {'RED': red.id(), 'NIR': nir.id()}))
    result = run_algorithm(plan['algorithm_id'], plan['parameters'], record_trace=True)
    output = project.mapLayer(result['layers'][0]['layer_id'])
    block = output.dataProvider().block(1, output.extent(), 3, 1)
    check('the prepared NDVI matches reference reflectance arithmetic and masks missing pixels',
          abs(block.value(0, 0) - 0.6) < 1e-6 and block.isNoData(0, 1) and block.isNoData(0, 2))
    trace = for_layer(output)
    checks = {row['rule']: row for row in trace['checks']}
    check('the NDVI record contains both input rasters, its extent, pixel size and NoData value',
          len(trace['inputs']) == 2 and checks['extent']['status'] == 'passed'
          and checks['pixel_size']['observed'] == [10, 10] and checks['nodata']['status'] == 'passed')
    check('the NDVI trace keeps a separate declaration for each acquired band',
          {row['format'] for row in trace['sources']} == {'red', 'nir'}
          and all(row['id'] == 'example-scene' and row['raster']['offset_applied'] is False for row in trace['sources']))
    crop = run_algorithm('filtermate:ndvi', {'RED': red.id(), 'NIR': nir.id(),
                                            'EXTENT': '700000,700019,6599990,6600000 [EPSG:2154]'}, record_trace=True)
    cropped = project.mapLayer(crop['layers'][0]['layer_id'])
    check('the NDVI crop preserves the input pixel grid', cropped.width() == 2 and cropped.height() == 1
          and cropped.extent().xMaximum() == 700020)
    check('the NDVI tool refuses the same input band twice', 'distinct' in refuses(
        run_algorithm, 'filtermate:ndvi', {'RED': red.id(), 'NIR': red.id()}))
    for layer in (red, nir, output, cropped):
        project.removeMapLayer(layer.id())


def service_area_check():
    from filter_mate.adapters.agent import processing_trace, source_metadata
    from filter_mate.adapters.public_api.processing_proposals import prepare, reviewed, service_area
    from filter_mate.adapters.public_api.processing_tools import run_algorithm
    from filter_mate.ui.widgets.agent_processing import ProcessingCatalogueDialog, ProcessingProposalDialog
    from filter_mate.adapters.public_api.processing_catalogue import catalogue
    from filter_mate.adapters.public_api.processing_proposals import revise

    project = QgsProject.instance()
    network = QgsVectorLayer('LineString?crs=EPSG:2154&field=connected:integer', 'Pedestrian routes', 'memory')
    features = []
    for index, coordinates in enumerate((
        [(700000, 6600000), (700500, 6600000)],
        [(700500, 6600000), (701000, 6600000)],
        [(700050, 6600010), (700350, 6600010)],
    )):
        feature = QgsFeature(network.fields())
        feature['connected'] = int(index < 2)
        feature.setGeometry(QgsGeometry.fromPolylineXY([QgsPointXY(x, y) for x, y in coordinates]))
        features.append(feature)
    network.dataProvider().addFeatures(features)
    network.updateExtents()
    project.addMapLayer(network)
    network_url = 'https://data.example.org/routes.gpkg'
    edition = {'id': 'routes-2025', 'title': 'Pedestrian routes', 'publisher': 'Example city',
               'page': 'https://data.example.org/datasets/routes?session=hidden',
               'metadata': {'licence': 'CC-BY-4.0', 'start': '2025-01-01'},
               'resources': [{'url': network_url, 'format': 'gpkg'}]}
    source_metadata.remember('example', 'https://data.example.org', 'ckan', [edition])
    source_metadata.attach(network, network_url)
    origin = {'x': 700000, 'y': 6600000, 'crs': 'EPSG:2154'}
    plan = service_area(network.id(), origin, 10, 4.5, 25)
    check('service area proposal records the real network, cost in hours and line output',
          plan['parameters']['INPUT'] == network.id() and any(
              abs(plan['parameters'][key] - 1 / 6) < 1e-10 for key in plan['units'] if plan['units'][key] == 'h')
          and [output['geometry'] for output in plan['outputs']] == ['line'])
    check('a required layer is checked before Processing creates any outputs',
          "INPUT" in refuses(prepare, 'native:buffer', {'DISTANCE': 11}))
    dialog = ProcessingCatalogueDialog(catalogue())
    dialog.query.setText('isochrone')
    dialog._search()
    dialog.results.setCurrentItem(dialog.results.topLevelItem(0))
    check('catalogue dialog displays a Processing candidate and enables preparation',
          'servicearea' in dialog.details.toPlainText() and dialog.prepare.isEnabled())
    dialog.close()
    editor = ProcessingProposalDialog(plan, [{'id': network.id(), 'name': network.name()}], revise)
    editor._validate()
    check('proposal editor verifies inputs before passing the run onward',
          editor.revised is not None and editor.revised['signature'] == plan['signature'])
    editor.close()
    output = run_algorithm(plan['algorithm_id'], plan['parameters'], record_trace=True)['layers'][0]
    reach = project.mapLayer(output['layer_id'])
    check('ten minutes at 4.5 km/h reaches 500 m, stops before 1 km and excludes the disconnected line',
          700499 <= reach.extent().xMaximum() < 701000 and abs(reach.extent().yMaximum() - 6600000) < .001)
    feature_ids = [feature.id() for feature in network.getFeatures()]
    network.selectByIds(feature_ids[:1])
    selection = prepare('native:buffer', {'INPUT': {'layer': network.id(), 'selected_only': True}, 'DISTANCE': 11})
    network.selectByIds(feature_ids[1:2])
    check('a saved proposal detects selection changes before running', 'changed' in refuses(reviewed, selection))
    network.removeSelection()
    network.setSubsetString('"connected" = 1')
    if network.subsetString():
        check('a saved proposal detects a changed source subset before running', 'changed' in refuses(reviewed, plan))
        network.setSubsetString('')
    distant = dict(origin, y=6600500)
    if 'POINT_TOLERANCE' in plan['parameters']:
        remote = service_area(network.id(), distant, 10, 4.5, 25)
        error = refuses(run_algorithm, remote['algorithm_id'], remote['parameters'], record_trace=True)
    else:
        error = refuses(service_area, network.id(), distant, 10, 4.5, 25)
    check('a start beyond the snap tolerance is refused', 'failed' in error.lower() or 'tolerance' in error.lower())
    trace = processing_trace.for_layer(reach)
    check('the output links to its completed run with arguments, inputs and runtime versions',
          trace['status'] == 'succeeded' and trace['parameters']['INPUT'] == network.id()
          and trace['qgis_version'] == Qgis.QGIS_VERSION and trace['layers'][0]['layer_id'] == reach.id())
    checks = {item['rule']: item for item in trace['checks']}
    check('the recorded checks describe the actual line output and measured extent',
          checks['geometry']['status'] == 'passed' and checks['geometry']['observed'] == 'line'
          and checks['crs']['observed'] == 'EPSG:2154' and checks['extent']['observed'][2] == reach.extent().xMaximum()
          and checks['feature_count']['observed'] == reach.featureCount())
    share = processing_trace.report_payload(dict(trace, messages=['details at /private/network.gpkg']))
    check('a report contains the reviewed output facts and omits project IDs and private paths',
          share['checks'] == trace['checks'] and share['parameters']['INPUT'] == [network.name()]
          and network.id() not in str(share) and '/private/' not in str(share))
    check('the exact edition and licence of an input survive in the output and report',
          source_metadata.sources_of(reach) == trace['sources'] and share['sources'][0]['id'] == 'routes-2025'
          and share['sources'][0]['metadata']['licence'] == 'CC-BY-4.0'
          and share['sources'][0]['page'] == 'https://data.example.org/datasets/routes')
    refuses(run_algorithm, 'native:buffer', {'INPUT': '/absent/input.gpkg'}, record_trace=True)
    failed = processing_trace.read()[-1]
    check('a failed attempt records no output and no local source path', failed['status'] == 'failed' and
          not failed['layers'] and '/absent/' not in str(failed))

    def cancel(_algorithm, _values, _context, feedback):
        feedback.cancel()
        return False, {}

    with patch('filter_mate.adapters.public_api.processing_tools._run', cancel):
        refuses(run_algorithm, plan['algorithm_id'], plan['parameters'], record_trace=True)
    cancelled = processing_trace.read()[-1]
    check('a cancelled attempt records a distinct state and no output', cancelled['status'] == 'cancelled'
          and not cancelled['layers'])
    project.removeMapLayer(network.id())
    project.removeMapLayer(reach.id())


def extension_check():
    from qgis.core import QgsSettings
    from filter_mate.adapters.agent import skill_sources
    from filter_mate.core.agent import skills
    from filter_mate.ui.controllers.agent_processing import _open_plugin_manager, diagnose

    calls = []

    class OldPluginManager:
        def showPluginManager(self):
            calls.append('opened')

    _open_plugin_manager(SimpleNamespace(pluginManagerInterface=OldPluginManager), 'QNEAT3')
    check('older QGIS can open the plugin manager without the search argument', calls == ['opened'])
    skill_dir = work / 'skill-profile'
    shutil.copytree(Path(package.__path__[0]) / 'docs/examples/skills/local-network-access',
                    skill_dir / 'local-network-access')
    manifest = skill_dir / 'local-network-access' / 'requirements.json'
    settings = QgsSettings()
    approvals = settings.value(skill_sources.APPROVED_KEY)
    try:
        with patch.object(skill_sources, 'user_folder', return_value=skill_dir), \
                patch.object(skill_sources, 'project_folder', return_value=None):
            assert not skill_sources.refresh()
            skill = skills.all_skills()['local-network-access']
            skill_sources.remember(skill)
            resources = diagnose({'skill': skill.name})['resources']
            check('a reviewed skill describes its live native algorithm and declared plugin alternatives',
                  skill_sources.approved(skill) and len(resources) == 3
                  and resources[0]['algorithm_states'][0]['status'] == 'eligible')
            manifest.write_text(manifest.read_text().replace('Reachable lines from one origin', 'Pedestrian network lines'))
            assert not skill_sources.refresh()
            check('editing a manifest requires approval of the new skill revision',
                  not skill_sources.approved(skills.all_skills()[skill.name]))
    finally:
        skills.set_extra({})
        if approvals is None:
            settings.remove(skill_sources.APPROVED_KEY)
        else:
            settings.setValue(skill_sources.APPROVED_KEY, approvals)


def main():
    from filter_mate.adapters.public_api.processing_proposals import prepare, reviewed
    from filter_mate.adapters.public_api import processing_models as models, processing_tools as tools
    from filter_mate.adapters.public_api.processing_catalogue import catalogue
    from filter_mate.adapters.public_api.processing_model_from_runs import from_runs
    from filter_mate.adapters.agent import data_store, processing_trace
    from filter_mate.adapters.agent.turn_effects import EffectsRecorder, apply_effects
    from filter_mate.core.agent.messages import ToolCallPart
    spec = {
        'name': 'buffer_centroids',
        'inputs': [{'name': 'INPUT', 'step': 'buffer', 'parameter': 'INPUT'},
                   {'name': 'DISTANCE', 'step': 'buffer', 'parameter': 'DISTANCE', 'default': 10}],
        'steps': [{'id': 'buffer', 'algorithm_id': 'native:buffer', 'parameters': {
            'INPUT': {'input': 'INPUT'}, 'DISTANCE': {'input': 'DISTANCE'}, 'SEGMENTS': 5}},
            {'id': 'centroids', 'algorithm_id': 'native:centroids', 'parameters': {
                'INPUT': {'step': 'buffer', 'output': 'OUTPUT'}, 'ALL_PARTS': False}}],
        'outputs': [{'name': 'RESULT', 'step': 'centroids', 'output': 'OUTPUT'}],
    }
    model = models.build_model(spec)
    check('a declarative chain builds a validated native model without files', model.validate()[0]
          and len(model.childAlgorithms()) == 2 and not model.sourceFilePath())
    bad = dict(spec, steps=[dict(spec['steps'][0], parameters={'INPUT': '/etc/passwd'})])
    check('a draft cannot embed a path as a layer input', 'wire' in refuses(models.build_model, bad))
    bad = dict(spec, steps=[dict(spec['steps'][0], parameters={'INPUT': {'step': 'centroids', 'output': 'OUTPUT'}}),
                           spec['steps'][1]])
    check('a draft cannot connect a future step or create a cycle', 'earlier' in refuses(models.build_model, bad))
    bad = dict(spec, inputs=[dict(spec['inputs'][0], parameter='DISTANCE'), spec['inputs'][1]])
    check('a scalar input cannot masquerade as a layer connection', 'checked type' in refuses(models.build_model, bad))

    class Models(QgsProcessingProvider):
        def id(self):
            return 'fmcheck'

        def name(self):
            return 'Test models'

        def supportsNonFileBasedOutput(self):
            return False

        def loadAlgorithms(self):
            self.addAlgorithm(model.create())
            self.addAlgorithm(CopyFeatures())

    class CopyFeatures(QgsProcessingAlgorithm):
        """An installed-provider algorithm which also uses Python scratch files."""
        def name(self):
            return 'copy_features'

        def displayName(self):
            return 'Copy features'

        def createInstance(self):
            return CopyFeatures()

        def initAlgorithm(self, config=None):
            self.addParameter(QgsProcessingParameterFeatureSource('INPUT', 'Features'))
            self.addParameter(QgsProcessingParameterFeatureSink('OUTPUT', 'Copy'))

        def processAlgorithm(self, parameters, context, feedback):
            if self.provider().id() != 'fmram':
                with tempfile.NamedTemporaryFile(prefix='provider-scratch-', delete=False) as scratch:
                    if hasattr(context, 'temporaryFolder'):  # QGIS 3.32: the context has a folder of its own
                        assert Path(scratch.name).is_relative_to(context.temporaryFolder())
            source = self.parameterAsSource(parameters, 'INPUT', context)
            sink, destination = self.parameterAsSink(parameters, 'OUTPUT', context, source.fields(),
                                                     source.wkbType(), source.sourceCrs())
            for feature in source.getFeatures():
                sink.addFeature(feature, QgsFeatureSink.FastInsert)
            return {'OUTPUT': destination}
    provider = Models()
    registry = QgsApplication.processingRegistry()
    before_provider = catalogue().search(limit=2)
    registry.addProvider(provider)
    page = catalogue().search(provider="fmcheck", revision=before_provider["revision"], offset=2)
    check('registered providers invalidate pages and expose all their algorithms',
          page['restarted'] and page['offset'] == 0 and page['total'] == 2)
    page = catalogue().search('isochrone', geometry='line', check=True)
    check('catalogue resolves isochrone aliases and real line output geometry',
          page['algorithms'][0]['id'].startswith('native:servicearea'))
    page = catalogue().search(limit=50)
    print(f'QGIS {Qgis.QGIS_VERSION} · {page["total"]} registered algorithms', flush=True)
    all_ids = []
    while True:
        all_ids.extend(row['id'] for row in page['algorithms'])
        if page['next_offset'] is None:
            break
        page = catalogue().search(limit=50, offset=page['next_offset'], revision=page['revision'])
    check('catalogue pagination covers the entire live registry', set(all_ids) == {a.id() for a in registry.algorithms()}
          and len(set(all_ids)) == len(all_ids))
    service_area_check()
    library_check()
    imagery_check()
    extension_check()
    found = tools.find_algorithms('model')
    row = next(row for row in found['algorithms'] if row['id'] == 'fmcheck:buffer_centroids')
    check('model discovery includes provider, type and memory capability', row['is_model'] and
          row['provider'] == 'fmcheck' and not row['requires_disk'])
    info = tools.describe_algorithm(row['id'])
    check('model description gives its actual steps and output parameters',
          {step['algorithm_id'] for step in info['steps']} == {'native:buffer', 'native:centroids'}
          and info['is_model'])
    diag = tools.diagnose_processing(algorithm_id='fmcheck:buffer_centroids')
    check('diagnostic reads live provider counts and the policy of the exact algorithm',
          any(row['id'] == 'fmcheck' and row['algorithm_count'] == 2 for row in diag['providers'])
          and diag['algorithm'] == {'id': 'fmcheck:buffer_centroids', 'status': 'eligible'})
    diag = tools.diagnose_processing(algorithm_id='fmcheck:missing', plugin_id='filtermate_no_such_plugin')
    check('diagnostic distinguishes a missing algorithm from a missing provider or plugin',
          diag['algorithm']['status'] == 'not_registered' and diag['algorithm']['provider_registered']
          and not diag['plugin']['listed'])
    project = QgsProject.instance()
    layer = QgsVectorLayer('Point?crs=EPSG:2154&field=value:integer', 'Points', 'memory')
    features = []
    for index in range(3):
        feature = QgsFeature(layer.fields())
        feature.setAttributes([index])
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(100 + index * 100, 200)))
        features.append(feature)
    layer.dataProvider().addFeatures(features)
    project.addMapLayer(layer)
    temp = Path(QgsProcessingUtils.tempFolder())
    root = Path(data_store.store_for(project).root)

    def outside_store():
        """What is in the temporary folder of Processing besides the agent's store (2026-11-29: the store is in it)."""
        return {path for path in temp.rglob('*') if root != path and root not in path.parents}
    before = outside_store()

    class RamProvider(Models):
        def id(self):
            return 'fmram'

        def supportsNonFileBasedOutput(self):
            return True

        def loadAlgorithms(self):
            self.addAlgorithm(CopyFeatures())
    ram_provider = RamProvider()
    registry.addProvider(ram_provider)
    candidate = prepare('fmram:copy_features', {'INPUT': layer.id()})
    before_removal = catalogue().search(limit=2)
    registry.removeProvider(ram_provider)
    page = catalogue().search(revision=before_removal['revision'], offset=2)
    check('removing a provider invalidates a prepared run and restarts catalogue pagination',
          'no Processing algorithm' in refuses(reviewed, candidate) and page['restarted'])
    ram_provider = RamProvider()
    registry.addProvider(ram_provider)
    result = tools.run_algorithm('fmram:copy_features', {'INPUT': layer.id()})
    ram_output = project.mapLayer(result['layers'][0]['layer_id'])
    check('a provider declaring vector memory support runs without choosing a disk folder',
          result['layers'][0]['feature_count'] == 3 and bool(data_store.managed_path(ram_output.source()))
          and ram_output.isTemporary()
          and not tools.describe_algorithm('fmram:copy_features')['requires_disk'])
    recorder = EffectsRecorder()
    recorder.before_call(ToolCallPart('model', 'run_algorithm', {}))
    result = tools.run_algorithm(row['id'], {'INPUT': layer.id()}, record_trace=True)
    trace_run_id = result['layers'][0]['trace_id']
    recorder.after_call()
    effect = recorder.finish()
    output = project.mapLayer(result['layers'][0]['layer_id'])
    check('a native model and its intermediate outputs stay in the store, a file temporary for QGIS',
          output.featureCount() == 3 and bool(data_store.managed_path(output.source())) and output.isTemporary()
          and outside_store() == before)
    output_id = output.id()
    apply_effects(effect, undo=True)
    check('model outputs participate in turn undo', project.mapLayer(output_id) is None)
    apply_effects(effect, undo=False)
    check('redo restores all model output features', project.mapLayer(output_id).featureCount() == 3)
    check('redo preserves the link to the original Processing run',
          processing_trace.for_layer(project.mapLayer(output_id))['run_id'] == trace_run_id)

    first = tools.run_algorithm('native:buffer', {'INPUT': layer.id(), 'DISTANCE': 11}, record_trace=True)
    second = tools.run_algorithm('native:centroids', {'INPUT': first['layers'][0]['layer_id']}, record_trace=True)
    definition = from_runs(processing_trace.read(), second['layers'][0]['trace_id'], 'traced_buffers')
    check('a model built from the trace wires the real intermediate layer and exposes the original input',
          len(definition['inputs']) == 1 and len(definition['steps']) == 2
          and definition['steps'][1]['parameters']['INPUT'] == {'step': 'step1', 'output': 'OUTPUT'})
    provider.addAlgorithm(models.build_model(definition))
    repeated = tools.run_algorithm('fmcheck:traced_buffers', {definition['inputs'][0]['name']: layer.id()})
    check('running the model made from the trace reproduces the output', repeated['layers'][0]['feature_count'] == 3)

    nested_spec = {'name': 'nested', 'inputs': [{'name': 'INPUT', 'step': 'first', 'parameter': 'INPUT'}],
                   'steps': [{'id': 'first', 'algorithm_id': row['id'], 'parameters': {'INPUT': {'input': 'INPUT'}}}],
                   'outputs': [{'name': 'FINAL', 'step': 'first', 'output': model.destinationParameterDefinitions()[0].name()}]}
    nested = models.build_model(nested_spec)
    provider.addAlgorithm(nested)
    result = tools.run_algorithm('fmcheck:nested', {'INPUT': layer.id()})
    check('nested model dependencies and destinations work', len(result['layers']) == 1 and
          result['layers'][0]['feature_count'] == 3 and outside_store() == before)

    # A model cannot hide a step which edits the project or runs code.
    from qgis.core import QgsProcessingModelChildAlgorithm
    unsafe = model.create()
    unsafe.setName('unsafe')
    child = QgsProcessingModelChildAlgorithm('native:selectbyexpression')
    child.setChildId('in_place')
    unsafe.addChildAlgorithm(child)
    provider.addAlgorithm(unsafe)
    check('a model cannot bypass the in-place algorithm rules',
          'step' in refuses(tools.describe_algorithm, 'fmcheck:unsafe'))
    missing = model.create()
    missing.setName('missing')
    child = QgsProcessingModelChildAlgorithm('uninstalled:no_algorithm')
    child.setChildId('missing')
    missing.addChildAlgorithm(child)
    provider.addAlgorithm(missing)
    check('a missing model dependency is reported before running',
          'missing algorithm' in refuses(tools.describe_algorithm, 'fmcheck:missing'))

    chosen = work / 'chosen'
    chosen.mkdir()
    from qgis.core import QgsProcessingContext
    # Before QGIS 3.32 the context has no folder of its own: a provider may write its scratch in QGIS' folder.
    own_folder = hasattr(QgsProcessingContext, 'setTemporaryFolder')
    from qgis.core import QgsRaster
    VALUE_FORMAT = Qgis.RasterIdentifyFormat.Value if hasattr(Qgis, 'RasterIdentifyFormat') \
        else QgsRaster.IdentifyFormatValue  # QGIS 3.22
    gdal_row = tools.find_algorithms('gdal translate')['algorithms']
    check('GDAL algorithms are discoverable and declare file-only storage',
          any(row['id'] == 'gdal:translate' and row['requires_disk'] for row in gdal_row))
    raster_path = data_store.new_path('input.tif')
    dataset = gdal.GetDriverByName('GTiff').Create(raster_path, 5, 5, 1, gdal.GDT_Float32)
    dataset.SetGeoTransform([0, 1, 0, 5, 0, -1])
    dataset.GetRasterBand(1).Fill(12)
    dataset = None
    raster = QgsRasterLayer(raster_path, 'Raster of the store', 'gdal')
    project.addMapLayer(raster)
    # 2026-11-29: a file-only provider no longer waits for Save project and layers: its files go in the store.
    result = tools.run_algorithm('gdal:translate', {'INPUT': raster.id()})
    output = project.mapLayer(result['layers'][0]['layer_id'])
    check('the real GDAL executable reads a raster of the store without a folder chosen first', output.isValid()
          and output.dataProvider().identify(output.extent().center(), VALUE_FORMAT).results()[1] == 12)
    check('external output and working files use the store, temporary for QGIS',
          bool(data_store.managed_path(output.source())) and output.isTemporary()
          and (outside_store() == before or not own_folder))
    data_store.persist(project, str(chosen / 'project.qgz'))
    check('saved, the output of the file-only provider is beside the project, no longer temporary',
          Path(output.source()).parent == chosen and not output.isTemporary())
    check('extra command-line options cannot be supplied', 'command-line' in refuses(
        tools.run_algorithm, 'gdal:translate', {'INPUT': raster.id(), 'EXTRA': '-of evil'}))
    layer.setSubsetString('"value" >= 1')
    layer.selectByExpression('"value" = 2')
    selected = layer.selectedFeatureIds()
    previous_temp = tempfile.tempdir
    result = tools.run_algorithm('fmcheck:copy_features', {'INPUT': {'layer': layer.id(), 'selected_only': True}})
    check('another registered provider receives a snapshot of just the requested selection',
          result['layers'][0]['feature_count'] == 1 and layer.featureCount() == 2
          and layer.selectedFeatureIds() == selected)
    check('provider Python scratch uses the store and process settings are restored',
          list(root.rglob('provider-scratch-*')) and tempfile.tempdir == previous_temp
          and outside_store() == before)
    mixed = dict(spec, name='mixed', steps=[spec['steps'][0], {'id': 'centroids',
                 'algorithm_id': 'fmcheck:copy_features', 'parameters': {'INPUT': {'step': 'buffer', 'output': 'OUTPUT'}}}])
    provider.addAlgorithm(models.build_model(mixed))
    result = tools.run_algorithm('fmcheck:mixed', {'INPUT': {'layer': layer.id(), 'selected_only': True}})
    check('models can combine providers with controlled intermediate storage',
          result['layers'][0]['feature_count'] == 1
          and tools.describe_algorithm('fmcheck:mixed')['requires_disk']
          and outside_store() == before)

    window = QMainWindow()
    face = SimpleNamespace(mainWindow=lambda: window)
    saved_paths = []
    result = models.open_model(definition=spec, iface_obj=face, on_saved=saved_paths.append)
    editor = models._EDITORS[-1]
    app.processEvents()
    check('the native graphical designer opens the built chain without saving or executing',
          result['opened'] and not result['saved'] and editor.model().validate()[0]
          and not editor.model().sourceFilePath())
    with patch('qgis.PyQt.QtWidgets.QFileDialog.getSaveFileName', return_value=('', '')):
        check('cancelling Save writes no model', not editor.saveModel(False) and not saved_paths)
    path = chosen / 'my_chain.model3'
    with patch('qgis.PyQt.QtWidgets.QFileDialog.getSaveFileName', return_value=(str(path), '')):
        check('Save uses the selected model file and reports a clickable output',
              editor.saveModel(False) and path.is_file() and saved_paths == [str(path)])
    check('a model saved outside the profile is available for this project session',
          any(row['id'] == 'filtermate_models:buffer_centroids'
              for row in tools.find_algorithms('model')['algorithms']))
    editor.close()
    models.open_model('fmcheck:buffer_centroids', iface_obj=face)
    copy_editor = models._EDITORS[-1]
    check('opening a registered model edits a draft without overwriting its source',
          copy_editor.model().validate()[0] and not copy_editor.model().sourceFilePath())
    copy_editor.close()
    models.open_model(iface_obj=face)
    blank = models._EDITORS[-1]
    check('a blank model editor is available directly without a definition or expert mode',
          blank.model() is not None and not blank.model().sourceFilePath())
    blank.close()
    window.close()
    saved = chosen / 'traced_project.qgz'
    data_store.persist(project, str(saved))
    check('Processing provenance persists in the project', project.write(str(saved)))
    check('reopening a project restores Processing provenance', project.read(str(saved))
          and processing_trace.for_layer(project.mapLayer(output_id))['run_id'] == trace_run_id)
    project.clear()
    check('closing the project releases saved-model session registration',
          registry.providerById('filtermate_models') is None)
    print('All agent Processing checks passed', flush=True)


try:
    main()
except Exception:
    traceback.print_exc()
    os._exit(1)
os._exit(0)
