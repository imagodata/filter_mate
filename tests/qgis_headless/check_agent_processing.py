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
os.environ['QGIS_CUSTOM_CONFIG_PATH'] = str(work / 'profile')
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
    from qgis.PyQt.QtCore import QTimer
    from qgis.PyQt.QtWidgets import QApplication, QComboBox, QDialogButtonBox, QPlainTextEdit
    from qgis.core import QgsField, QgsLayoutItemMap
    from filter_mate.adapters.agent import reference_store, source_metadata
    from filter_mate.adapters.agent.processing_trace import attach_reference, for_layer, report_payload
    from filter_mate.adapters.agent.recipes_store import write_recipes
    from filter_mate.adapters.public_api.processing_tools import describe_algorithm, run_algorithm
    from filter_mate.core.agent import library
    from filter_mate.ui.controllers.agent_library import LibraryDialog, _store, _stored, open_library

    preset = next(item for item in library.BUILT_IN if item['id'] == 'territorial-study')
    roles = [dict(role, fields=[field]) for role, field in zip(preset['recipe']['roles'], ('building_id', 'zone_code'))]
    prepared = library.collection(dict(preset, recipe=dict(preset['recipe'], roles=roles)))
    origin = QgsProject()
    _store(origin, False, prepared)
    collection_path = work / 'territorial-study.json'
    collection_path.write_bytes(library.write_collection(_stored(origin, False)[0]))
    collection = library.read_collection(collection_path.read_bytes())
    project = QgsProject.instance()
    assert _stored(project, False) == []

    def polygons(title, polygons_wkt, field=''):
        layer = QgsVectorLayer('Polygon?crs=EPSG:2154' + (f'&field={field}:string' if field else ''), title, 'memory')
        features = []
        for wkt in polygons_wkt:
            feature = QgsFeature(layer.fields())
            feature.setGeometry(QgsGeometry.fromWkt(wkt))
            features.append(feature)
        layer.dataProvider().addFeatures(features)
        layer.updateExtents()
        project.addMapLayer(layer)
        return layer

    buildings = polygons('Buildings', ['POLYGON ((0 0,10 0,10 10,0 10,0 0))', 'POLYGON ((20 0,30 0,30 10,20 10,20 0))'],
                         'building_id')
    zoning = polygons('Zoning', ['POLYGON ((5 0,15 0,15 10,5 10,5 0))'], 'zone_code')
    homonym = polygons('Buildings', ['POLYGON ((50 0,60 0,60 10,50 10,50 0))'], 'building_id')
    source_metadata.keep(buildings, [{'id': 'building-edition', 'title': 'Building reference'}])
    source_metadata.keep(zoning, [{'id': 'zoning-edition', 'title': 'Zoning reference'},
                                  {'id': '67377699831ee9d824c40cbc', 'platform': 'datagouv', 'service': 'wfs', 'format': 'wfs',
                                   'accessed': '2026-12-12T20:00:00+00:00', 'metadata': {'bbox': [-180, -90, 180, 90],
                                   'requested_bbox': [4.9985, 47.238, 5.033, 47.269]},
                                   'vector_observation': {'mode': 'copy', 'server_count': 2, 'copied_count': 1,
                                                          'copy_complete': False}}])
    write_recipes([{'id': 'another-analysis', 'name': 'Saved analysis', 'steps': [
        {'tool': 'run_algorithm', 'arguments': {'algorithm_id': 'native:intersection'}, 'label': 'Intersection'}]}], project)
    example = Path(package.__path__[0]) / 'docs/examples/skills/local-network-access'
    template = (example / 'SKILL.md').read_text(encoding='utf-8')
    for folder in ('profile', 'project'):
        name = f'{folder}-example'
        path = work / folder / name / 'SKILL.md'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(template.replace('local-network-access', name), encoding='utf-8')
        shutil.copyfile(example / 'requirements.json', path.with_name('requirements.json'))
    with patch('filter_mate.adapters.agent.skill_sources.user_folder', return_value=work / 'profile'), \
            patch('filter_mate.adapters.agent.skill_sources.project_folder', return_value=work / 'project'):
        dialog = LibraryDialog(SimpleNamespace(panel=QMainWindow(), _memory_generation=1))
    preview = []

    def accept_import():
        picker = QApplication.activeModalWidget()
        preview.append(picker.findChild(QPlainTextEdit).toPlainText())
        picker.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()

    with patch('filter_mate.ui.controllers.agent_library.QFileDialog.getOpenFileName',
               return_value=(str(collection_path), '')):
        QTimer.singleShot(0, accept_import)
        dialog._import()
    check('the import previews the filename and revision before transferring its roles to a second project',
          collection_path.name in preview[0] and library.revision(collection)[:12] in preview[0]
          and _stored(project, False) == [collection] and collection['recipe']['roles'] == roles)
    dialog.kind.setCurrentIndex(dialog.kind.findData('skill'))
    dialog.query.setText('example')
    origins = {dialog.rows.item(index).text().rsplit(' · ', 1)[-1] for index in range(dialog.rows.count())}
    check('opening the library refreshes profile and project skills with separate origins',
          origins == {'Profile skill', 'Project skill'})
    check('the library previews declared requirements from a project or profile skill',
          'Reachable lines from one origin' in dialog.details.toPlainText()
          and 'native:serviceareafrompoint · Available to the Agent' in dialog.details.toPlainText())
    dialog.kind.setCurrentIndex(dialog.kind.findData('recipe'))
    dialog.query.setText('saved analysis')
    check('the library indexes existing project recipes', dialog.rows.count() == 1 and not dialog.export.isEnabled())
    dialog._choose_draft()
    check('opening a saved recipe from the library goes to its review in the history', dialog.chosen == ('saved_recipe', 'another-analysis'))
    dialog.kind.setCurrentIndex(dialog.kind.findData('skill'))
    dialog.query.setText('/network-analysis')
    details = dialog.details.toPlainText()
    incompatible = 'QNEAT3' if Qgis.QGIS_VERSION_INT >= 40000 else 'QNEAT'
    compatible = 'QNEAT' if incompatible == 'QNEAT3' else 'QNEAT3'
    blocks = [block for block in details.split('\n\n') if 'Local polygon isochrones' in block]
    check('the bundled network skill distinguishes available native lines and version-specific plugin candidates',
          'native:serviceareafrompoint · Available to the Agent' in details
          and len(blocks) == 2 and any(f'\n{incompatible} · Plugin missing' in block
                                      and 'Outside the declared QGIS range' in block for block in blocks)
          and any(f'\n{compatible} · Plugin missing' in block
                  and 'Outside the declared QGIS range' not in block for block in blocks))
    dialog._choose_draft()
    check('the library opens a built-in skill as an editable slash command',
          dialog.rows.count() == 1 and dialog.chosen == ('draft', '/network-analysis '))
    dialog.kind.setCurrentIndex(dialog.kind.findData('collection'))
    dialog.query.setText('zoning')
    check('the library exposes a searchable collection and its Processing dependency',
          dialog.rows.count() == 2 and 'native:intersection' in dialog.details.toPlainText() and dialog.recipe.isEnabled())
    dialog.query.setText('regional population in Europe')
    europe, _origin = dialog._entry()
    check('the Europe collection offers a GISCO download and a dated Eurostat CSV without a service connection',
          dialog.rows.count() == 1 and europe['id'] == 'europe-regional-population'
          and any('startPeriod=2024' in row['url'] for row in europe['references'])
          and any(row['url'].endswith('.geojson') for row in europe['references']))
    dialog.kind.setCurrentIndex(dialog.kind.findData('product'))
    dialog.query.setText('GISCO 2024')
    details = dialog.details.toPlainText()
    check('the GISCO product shows the usage terms and a dated QGIS observation',
          dialog.rows.count() == 1 and 'Non-commercial' in details and '© EuroGeographics' in details
          and 'EPSG:3035' in details and 'BE341 and LU000' in details)
    dialog.query.setText('Perrigny-lès-Dijon')
    terms = dialog.details.toPlainText()
    check('the product card shows declared metadata, its reference, unknown fields and actual acquisition evidence',
          dialog.rows.count() == 1 and 'Licence Ouverte' in terms and 'Resolution or scale · Unknown' in terms
          and 'Metadata references' in terms and 'The copy count differs from the service count for that request.' in terms
          and 'Coverage of the requested area is unverified.' in terms)
    dialog.draft.click()
    check('using a product card prepares a draft with its exact catalogue and identifier',
          dialog.chosen[0] == 'draft' and 'datagouv / 67377699831ee9d824c40cbc' in dialog.chosen[1])
    dialog.query.setText('emodnet__mean')
    details = dialog.details.toPlainText()
    check('the EMODnet card distinguishes the declared vertical datum from the observed raster',
          dialog.rows.count() == 1 and 'Lowest Astronomical Tide (LAT)' in details
          and '10 × 9 GeoTIFF' in details and 'GetCapabilities' in details)
    dialog.query.setText('GEBCO_2026')
    details = dialog.details.toPlainText()
    check('the GEBCO card reports the coastal datum caveat with its edition-specific citation',
          dialog.rows.count() == 1 and 'Some shallow-water inputs use a different reference.' in details
          and '/gebco2026-grid' in details and 'The subset had no CRS assigned in QGIS.' in details)
    dialog.query.setText('litto3d-finistere-2014')
    check('the Litto3D card shows its published mainland vertical reference',
          dialog.rows.count() == 1 and 'IGN69' in dialog.details.toPlainText()
          and 'tile 0141_6831 at 1 m' in dialog.details.toPlainText())
    dialog.kind.setCurrentIndex(dialog.kind.findData('collection'))
    dialog.query.setText('zoning')
    dialog.rows.setCurrentRow(1)
    check('the imported collection displays the required fields for both geometry roles',
          'Required fields · building_id' in dialog.details.toPlainText()
          and 'Required fields · zone_code' in dialog.details.toPlainText())

    field_index = zoning.fields().indexFromName('zone_code')
    zone_field = QgsField(zoning.fields().at(field_index))
    project_layers = set(project.mapLayers())
    missing_input = []

    def inspect_blocked_binding():
        picker = QApplication.activeModalWidget()
        building_picker, zoning_picker = picker.findChildren(QComboBox)
        building_picker.setCurrentIndex(building_picker.findData(buildings.id()))
        ok = picker.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok)
        missing_input.append(not ok.isEnabled() and all(not zoning_picker.itemData(index)
                                                       for index in range(zoning_picker.count())))
        picker.reject()

    assert zoning.dataProvider().deleteAttributes([field_index])
    zoning.updateFields()
    try:
        dialog.chosen = None
        dialog._show()
        unavailable = dialog.details.toPlainText()
        QTimer.singleShot(0, inspect_blocked_binding)
        dialog.recipe.click()
        check('an imported recipe shows the unavailable role and blocks binding while its field is missing',
              f"Input unavailable in this project: {roles[1]['label']}" in unavailable and missing_input == [True]
              and dialog.chosen is None and set(project.mapLayers()) == project_layers)
    finally:
        assert zoning.dataProvider().addAttributes([zone_field])
        zoning.updateFields()
        dialog._show()

    missing_provider = library.collection(dict(
        collection, id='collection-missing-provider', title='Missing provider example',
        recipe=dict(collection['recipe'], algorithm='fmuninstalled:intersection')))
    provider_status = []

    def open_provider_details():
        picker = QApplication.activeModalWidget()
        picker.query.setText(missing_provider['title'])
        provider_status.append((picker.rows.count(), picker.recipe.text(), picker.details.toPlainText()))
        if picker.recipe.isEnabled():
            picker.recipe.click()
        else:
            picker.reject()

    with patch('filter_mate.ui.controllers.agent_library._stored',
               side_effect=lambda _project, profile: [] if profile else [missing_provider]), \
            patch('filter_mate.ui.controllers.agent_library.open_catalogue') as open_catalogue:
        QTimer.singleShot(0, open_provider_details)
        open_library(dialog.chat)
    check('a collection with a missing provider opens the Processing catalogue at its algorithm without running it',
          provider_status[0][:2] == (1, 'Processing catalogue')
          and 'fmuninstalled:intersection · Not registered' in provider_status[0][2]
          and open_catalogue.call_args.kwargs == {'query': 'fmuninstalled:intersection'}
          and set(project.mapLayers()) == project_layers)

    choices = []

    def bind():
        picker = QApplication.activeModalWidget()
        building_picker = picker.findChildren(QComboBox)[0]
        choices.append(building_picker.currentData() == '' and building_picker.findData(homonym.id()) > 0
                       and any('Missing fields · building_id' in building_picker.itemText(index)
                               and not building_picker.model().item(index).isEnabled()
                               for index in range(building_picker.count())))
        for combo, layer in zip(picker.findChildren(QComboBox), (buildings, zoning)):
            combo.setCurrentIndex(combo.findData(layer.id()))
        buttons = picker.findChild(QDialogButtonBox)
        buttons.button(QDialogButtonBox.StandardButton.Ok).click()

    QTimer.singleShot(0, bind)
    dialog._choose_recipe()
    action, proposal = dialog.chosen
    check('binding a portable recipe selects the correct layers even when two share a name',
          choices == [True] and action == 'recipe' and proposal['parameters']['INPUT'] == buildings.id()
          and proposal['parameters']['OVERLAY'] == zoning.id())
    dialog.deleteLater()
    layer, layout = library_recipe_check(project, proposal, collection, buildings)
    areas = [feature.geometry().area() for feature in layer.getFeatures()]
    check('the territorial recipe reproduces the reference intersection and records its trace',
          areas == [50.0] and for_layer(layer)['status'] == 'succeeded')
    clip = describe_algorithm('native:clip')
    clipped = run_algorithm('native:clip', {'INPUT': buildings.id(), 'OVERLAY': zoning.id()})
    clipped_layer = project.mapLayer(clipped['layers'][0]['layer_id'])
    check('clip preserves input fields while the same intersection also carries the zoning fields',
          {'INPUT', 'OVERLAY', 'OUTPUT'} <= {field['name'] for field in clip['parameters']}
          and [feature.geometry().area() for feature in clipped_layer.getFeatures()] == areas
          and 'building_id' in clipped_layer.fields().names() and 'zone_code' not in clipped_layer.fields().names()
          and {'building_id', 'zone_code'} <= set(layer.fields().names()))
    project.removeMapLayer(clipped_layer.id())
    observations = {item['rule']: item['observed'] for item in report_payload(for_layer(layer))['checks']}
    check('the trace measures the sum of polygon areas in square metres and counts identical geometries',
          observations['planar_area_m2'] == 50.0 and observations['duplicate_geometries'] == 0)
    credits = layout.itemById('filtermate-source-credits')
    check('the next reviewed step makes a map of the actual intersection layer',
          any(isinstance(item, QgsLayoutItemMap) and item.layers() == [layer] for item in layout.items()))
    check('the print layout records both source editions on the map',
          'building-edition' in credits.text() and 'zoning-edition' in credits.text())
    check('the source counts and incomplete acquisition are preserved in the shareable Processing trace',
          any(item.get('vector_observation', {}).get('copy_complete') is False
              and item['vector_observation']['server_count'] == 2
              and item['metadata']['licence_reference'].startswith('https://www.data.gouv.fr/datasets/')
              for item in report_payload(for_layer(layer))['sources']))
    private_citation = {'id': 'private-reference', 'metadata': {'licence_reference': 'https://127.0.0.1/api?key=private'}}
    exported = report_payload(dict(for_layer(layer), sources=[private_citation]))
    check('the licence export omits private addresses', 'licence_reference' not in exported['sources'][0]['metadata'])
    from filter_mate.core.agent.library_products import ADMIN_EXPRESS_2026
    official = source_metadata.acquired({'id': ADMIN_EXPRESS_2026, 'platform': 'ign_wfs', 'service': 'wfs'})
    changed = dict(official, metadata=dict(official['metadata'], licence='/tmp/private-licence.txt'))
    declared, redacted = report_payload(dict(for_layer(layer), sources=[official, changed]))['sources']
    check('the report preserves the declared bilingual licence and still redacts a private path',
          declared['metadata']['licence'] == 'Licence Ouverte / Open Licence 2.0'
          and redacted['metadata']['licence'] == '[redacted]')
    citation = reference_store.pin(project, collection['references'][0])
    assert 'review' not in citation
    citation = reference_store.mark_reviewed(project, citation['url'])
    attach_reference(for_layer(layer)['run_id'], citation, project)
    check('a dated manual review of a project reference is preserved in the exported evidence',
          citation['review']['method'] == 'manual' and reference_store.read(project) == [citation]
          and report_payload(for_layer(layer))['references'] == [citation])
    reference_dialog = LibraryDialog(SimpleNamespace(panel=QMainWindow(), _memory_generation=1))
    reference_dialog.kind.setCurrentIndex(reference_dialog.kind.findData('reference'))
    reference_dialog.query.setText('cartes.gouv.fr')
    check('search finds a pinned project reference by its URL and shows its manual review',
          reference_dialog.rows.count() == 1 and citation['review']['date'] in reference_dialog.details.toPlainText())
    reference_actions = []

    def click_reference_action(label):
        picker = QApplication.activeModalWidget()
        reference_actions.append([button.text() for button in picker.buttons()])
        button = next((button for button in picker.buttons() if button.text() == label), None)
        if button is None:
            picker.reject()
        else:
            button.click()

    def choose_collection_reference():
        picker = QApplication.activeModalWidget()
        picker.kind.setCurrentIndex(picker.kind.findData('collection'))
        picker.query.setText(collection['title'])
        index = next(index for index in range(picker.rows.count())
                     if picker.rows.item(index).text().endswith(' · This project'))
        picker.rows.setCurrentRow(index)
        QTimer.singleShot(0, lambda: click_reference_action('Find reference in chat'))
        picker.references.click()

    before = reference_store.read(project)
    with patch('filter_mate.ui.controllers.agent_library.QDesktopServices.openUrl', return_value=False) as browse:
        QTimer.singleShot(0, lambda: click_reference_action('Open reference…'))
        reference_dialog.draft.click()
        check('an unavailable reference link leaves the manual review and bibliography intact',
              browse.call_count == 1 and browse.call_args.args[0].toString() == citation['url']
              and 'Find reference in chat' in reference_actions[-1] and reference_store.read(project) == before)
        QTimer.singleShot(0, lambda: click_reference_action('Find reference in chat'))
        reference_dialog.draft.click()
        check('the pinned reference recovery drafts a search using its title without reopening the old link',
              reference_dialog.chosen[0] == 'draft' and citation['title'] in reference_dialog.chosen[1]
              and citation['url'] not in reference_dialog.chosen[1] and browse.call_count == 1)
        with patch.object(reference_dialog.chat.panel, 'insert_draft_text', create=True) as draft, \
                patch('filter_mate.ui.controllers.agent_library.choose_reference', return_value=collection['references'][0]):
            QTimer.singleShot(0, choose_collection_reference)
            open_library(reference_dialog.chat)
        check('an imported collection offers editable reference recovery without opening its link or pinning a result',
              draft.call_count == 1 and collection['references'][0]['title'] in draft.call_args.args[0]
              and collection['references'][0]['url'] not in draft.call_args.args[0]
              and browse.call_count == 1 and reference_store.read(project) == before
              and 'Mark as reviewed' not in reference_actions[-1])
    reference_dialog.deleteLater()
    project.layoutManager().removeLayout(layout)
    for item in (buildings, zoning, homonym, layer):
        project.removeMapLayer(item.id())


def library_recipe_check(project, proposal, collection, buildings):
    import json
    from dataclasses import replace
    from qgis.PyQt.QtCore import QTimer
    from qgis.PyQt.QtWidgets import QApplication, QDialogButtonBox, QToolBox
    from qgis.core import QgsField, QgsLayoutItemMap
    from filter_mate.adapters.agent.recipes_store import read_recipes
    from filter_mate.adapters.agent.settings import load_settings
    from filter_mate.adapters.public_api.filter_mate_public_api import FilterMatePublicAPI
    from filter_mate.core.agent import library
    from filter_mate.core.agent.messages import ToolCallPart
    from filter_mate.core.agent.tool_catalog import chat_tools
    from filter_mate.core.agent.tool_executor import ToolExecutor
    from filter_mate.ui.controllers.agent_chat_controller import AgentChatController
    from filter_mate.ui.controllers.agent_processing import _review, propose

    host = QToolBox()
    api = FilterMatePublicAPI(None)
    chat = AgentChatController(lambda page: host.addItem(page, 'AGENT'), SimpleNamespace(get_public_api=lambda: api), host)
    chat._posture = 'act'
    chat._ask_name = lambda *_: 'Local study copy'
    before = set(project.mapLayers())
    layout_name = proposal['layout_name']

    def save():
        dialog = QApplication.activeModalWidget()
        buttons = dialog.findChild(QDialogButtonBox)
        button = next(item for item in buttons.buttons() if item.text() == 'Save a recipe copy')
        button.click()
        if dialog.revised is None:
            dialog.reject()

    try:
        tool = next(spec for spec in chat_tools() if spec.name == 'propose_processing')
        executor = ToolExecutor((tool,), {tool.name: lambda args: propose(chat, args)})
        step = {'id': 'overlay', 'algorithm_id': 'native:intersection', 'parameters': proposal['parameters'],
                'names': {'OUTPUT': 'Exposed buildings'}}
        with patch('filter_mate.ui.controllers.agent_processing._show_proposal') as show:
            result = executor.execute(ToolCallPart('single-overlay-review', tool.name, {
                'steps': [step], 'algorithm_id': step['algorithm_id'], 'parameters': step['parameters'],
                'layout_name': layout_name}))
        plan = show.call_args.args[1] if show.called else {}
        check('one intersection step opens a single review with its output name and map title',
              not result.is_error and json.loads(result.content)['layout_name'] == layout_name
              and 'steps' not in plan and plan['names'] == step['names']
              and plan['parameters']['INPUT'] == buildings.id()
              and set(project.mapLayers()) == before and project.layoutManager().layoutByName(layout_name) is None)
        offered, handlers, _ = chat.tools_and_handlers(load_settings())
        map_tool = next(spec for spec in offered if spec.name == 'propose_processing_map')
        executor = ToolExecutor((map_tool,), handlers)
        arguments = {'algorithm_id': step['algorithm_id'], 'parameters': step['parameters'],
                     'layout_name': layout_name, 'names': step['names']}
        with patch('filter_mate.ui.controllers.agent_processing._show_proposal') as show:
            mapped = executor.execute(ToolCallPart('direct-map', map_tool.name, arguments))
            mapped_plan = show.call_args.args[1] if show.called else {}
        check('the direct map tool uses the registered chat handler and proposes the same unexecuted intersection',
              not mapped.is_error and json.loads(mapped.content)['layout_name'] == layout_name
              and mapped_plan['signature'] == plan['signature'] and set(project.mapLayers()) == before
              and project.layoutManager().layoutByName(layout_name) is None)
        blank = executor.execute(ToolCallPart('blank-map', map_tool.name, dict(arguments, layout_name=' ')))
        check('the direct map tool refuses a blank layout title before opening a review', blank.is_error)
        QTimer.singleShot(0, save)
        _review(chat, None, proposal, chat._memory_generation)
        recipe = next(row for row in read_recipes(project) if row['name'] == 'Local study copy')
        check('the reviewed copy saves both steps and its original revision without running either step',
              set(project.mapLayers()) == before and project.layoutManager().layoutByName(layout_name) is None
              and len(recipe['steps']) == 2 and recipe['collection']['revision'] == library.revision(collection))

        saved_path = str(work / 'collection-recipe.qgs')
        previous_path = project.fileName()
        try:
            assert project.write(saved_path)
        finally:
            project.setFileName(previous_path)
        reader = QgsProject()
        assert reader.read(saved_path)
        check('reopening the destination project preserves the collection revision and role requirements',
              any(item == recipe for item in read_recipes(reader)))
        del reader

        disabled = replace(load_settings(), tool_rules='{"run_algorithm": "never"}')
        with patch('filter_mate.ui.controllers.agent_chat_controller.load_settings', return_value=disabled):
            check('a saved collection recipe uses current tool permissions before making any output',
                  not chat.run_recipe(recipe['id']) and set(project.mapLayers()) == before)

        field_index = buildings.fields().indexFromName('building_id')
        field = QgsField(buildings.fields().at(field_index))
        assert buildings.dataProvider().deleteAttributes([field_index])
        buildings.updateFields()
        check('replay checks the fields again after the destination layer schema changes',
              not chat.run_recipe(recipe['id']) and set(project.mapLayers()) == before)
        assert buildings.dataProvider().addAttributes([field])
        buildings.updateFields()

        assert chat.run_recipe(recipe['id'])
        first = set(project.mapLayers()) - before
        assert len(first) == 1
        output = project.mapLayer(first.pop())
        layout = project.layoutManager().layoutByName(layout_name)
        assert layout is not None
        assert chat.run_recipe(recipe['id'])
        replayed = project.layoutManager().layoutByName(layout_name + ' (2)')
        replayed_ids = set(project.mapLayers()) - before - {output.id()}
        check('running the same saved copy again gives the new layout its own name and newly made layer',
              len(replayed_ids) == 1 and replayed is not None
              and any(isinstance(item, QgsLayoutItemMap) and [layer.id() for layer in item.layers()] == list(replayed_ids)
                      for item in replayed.items()))
        project.layoutManager().removeLayout(replayed)
        for layer_id in replayed_ids:
            project.removeMapLayer(layer_id)
        return output, layout
    finally:
        chat.shutdown()
        host.close()


def your_skills_check():
    """« Your skills » of the library: the real form writes a skill the agent then reads, and nothing is lost."""
    from qgis.PyQt.QtCore import QTimer
    from qgis.PyQt.QtWidgets import QApplication, QMessageBox
    from filter_mate.adapters.agent import skill_sources
    from filter_mate.core.agent import skills
    from filter_mate.ui.controllers import agent_your_skills
    from filter_mate.ui.controllers.agent_library import LibraryDialog
    from filter_mate.ui.dialogs.skill_editor import SkillEditor

    folder = work / 'your skills' / 'skills'  # missing at first, with a space
    missing = work / 'no-project-skills'
    met = []

    def fill(**texts):
        def act():
            form = QApplication.activeModalWidget()
            met.append(type(form))
            for field, text in texts.items():
                widget = getattr(form, field)
                (widget.setPlainText if field == 'body' else widget.setText)(text)
            form.save_button.click()
            if form.isVisible():  # refused: what it says is kept, and the bench does not hang
                met.append(form.problem.text())
                with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
                    form.reject()
        QTimer.singleShot(0, act)

    with patch.object(skill_sources, 'user_folder', return_value=folder), \
            patch.object(skill_sources, 'project_folder', return_value=missing):
        dialog = LibraryDialog(SimpleNamespace(panel=QMainWindow(), _memory_generation=1))
        yours = dialog.yours
        fill(title='Été : zones "à risque"', summary='When I ask for: the flooded parcels #1',
             body='1. Filter `Parcelles`.\n\n---\n2. Count them.')
        yours.new.trigger()
        path = folder / 'ete-zones-a-risque' / 'SKILL.md'
        made = skills.all_skills().get('ete-zones-a-risque')
        check('your skills: the form writes the file in the folder of the profile, made when missing',
              met == [SkillEditor] and path.is_file() and [entry.name for entry in path.parent.iterdir()] == ['SKILL.md'])
        check('your skills: what was typed is read back as typed, and the agent is not to ask for it',
              made is not None and (made.title, made.summary) == ('Été : zones "à risque"',
                                                                 'When I ask for: the flooded parcels #1')
              and made.body.strip() == '1. Filter `Parcelles`.\n\n---\n2. Count them.' and skill_sources.approved(made))
        check('your skills: the library stands on the skill just written, all of its text shown',
              dialog._entry()[0].get('skill') == made.name and '2. Count them.' in dialog.details.toPlainText())
        yours.refresh()
        yours.switch.trigger()
        check('your skills: turned off, the agent no longer sees it and the library still shows it',
              made.name not in skills.all_skills() and path.is_file() and '(turned off)' in dialog.rows.currentItem().text()
              and not dialog.draft.isEnabled())
        yours.refresh()
        yours.switch.trigger()
        check('your skills: turned on, the agent sees it again', made.name in skills.all_skills())

        elsewhere = work / 'from a colleague.md'
        elsewhere.write_text('# Count the trees\n\nCount the trees of each street.\n', encoding='utf-8')
        fill(summary='When I ask for the trees of a street')
        with patch.object(agent_your_skills.QFileDialog, 'getOpenFileName', return_value=(str(elsewhere), '')):
            yours.file.trigger()
        taken = skills.all_skills().get('count-the-trees')
        check('your skills: a text from a file is written too, and asked for at its first use',
              taken is not None and 'Count the trees of each street.' in taken.body and not skill_sources.approved(taken))

        with patch.object(yours, '_asked', return_value=True), patch.object(yours, '_say') as said, \
                patch.object(yours, '_open'):
            yours.refresh()
            yours.gone.trigger()
        gone = not (folder / 'count-the-trees').exists()
        check('your skills: removed, it is in the trash, or it is still there and the user is told',
              gone != bool(said.call_count) and gone != ('count-the-trees' in skills.all_skills()))
        print('INFO the skill removed went to the trash: ' + str(gone), flush=True)
        dialog.deleteLater()
    skills.set_extra({})


def library_model_check(registry, spec, face):
    from qgis.PyQt.QtCore import QTimer
    from qgis.PyQt.QtWidgets import QApplication
    from filter_mate.adapters.public_api import processing_install, processing_models
    from filter_mate.ui.controllers.agent_library import LibraryDialog, open_library

    project = QgsProject.instance()
    project_provider = registry.providerById('project')
    add_model = getattr(project_provider, 'add_model', None) or project_provider.addModel
    add_model(processing_models.build_model(dict(spec, name='library_model')))
    available, default = processing_install._folders('model')
    folder = Path(available[0] if available else default)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / 'library_model.model3'
    assert processing_models.build_model(dict(spec, name='library_model')).toFile(str(path))
    saved = path.read_bytes()
    registry.providerById('model').refreshAlgorithms()

    chat = SimpleNamespace(panel=face.mainWindow(), _memory_generation=1)
    dialog = LibraryDialog(chat)
    dialog.kind.setCurrentIndex(dialog.kind.findData('model'))
    dialog.query.setText('library_model')
    ids = {dialog.rows.item(index).text() for index in range(dialog.rows.count())}
    check('same-named project and profile models have separate library items and origins', len(ids) == 2
          and any('Project model' in item for item in ids) and any('Profile model' in item for item in ids))
    dialog.query.setText('project:library_model')
    check('the selected model shows the actual child algorithms and its availability', dialog.rows.count() == 1
          and 'native:buffer' in dialog.details.toPlainText() and 'Available to the Agent' in dialog.details.toPlainText())
    dialog.query.setText('fmcheck:missing')
    check('the library shows a missing dependency without hiding the model draft', dialog.rows.count() == 1
          and 'missing algorithm' in dialog.details.toPlainText() and dialog.draft.isEnabled())
    dialog.deleteLater()

    before = len(project.mapLayers())

    def select_profile_model():
        picker = QApplication.activeModalWidget()
        picker.kind.setCurrentIndex(picker.kind.findData('model'))
        picker.query.setText('model:library_model')
        picker.draft.click()

    QTimer.singleShot(0, select_profile_model)
    with patch('filter_mate.adapters.public_api.gui_control._face', return_value=face):
        open_library(chat)
    editor = processing_models._EDITORS[-1]
    check('the library opens a real QGIS draft without touching the model file or adding a layer',
          editor.model().name() == 'library_model' and not editor.model().sourceFilePath()
          and path.read_bytes() == saved and len(project.mapLayers()) == before)
    editor.close()
    return path


def chain_check():
    import json

    from qgis.PyQt.QtCore import QTimer
    from qgis.PyQt.QtWidgets import QApplication, QDialogButtonBox, QToolBox
    from qgis.core import QgsLayoutItemMap
    from filter_mate.adapters.agent.processing_trace import for_layer
    from filter_mate.adapters.public_api.filter_mate_public_api import FilterMatePublicAPI
    from filter_mate.adapters.public_api.processing_proposals import prepare_chain, reviewed
    from filter_mate.core.agent.messages import ToolCallPart
    from filter_mate.core.agent.tool_catalog import chat_tools
    from filter_mate.core.agent.tool_executor import ToolExecutor
    from filter_mate.ui.controllers.agent_chat_controller import AgentChatController
    from filter_mate.ui.controllers.agent_processing import _review, propose

    project = QgsProject.instance()
    point = QgsVectorLayer('Point?crs=EPSG:2154', 'Chain anchor', 'memory')
    feature = QgsFeature()
    feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(700000, 6600000)))
    point.dataProvider().addFeatures([feature])
    point.updateExtents()
    project.addMapLayer(point)
    homonym = QgsVectorLayer('Polygon?crs=EPSG:2154', 'Reviewed buffer', 'memory')
    project.addMapLayer(homonym)
    before = set(project.mapLayers())
    steps = [
        {'id': 'buffer', 'algorithm_id': 'native:buffer', 'parameters': {'INPUT': point.id(), 'DISTANCE': 12}},
        {'id': 'center', 'algorithm_id': 'native:centroids', 'parameters': {'INPUT': {'step': 'buffer', 'output': 'OUTPUT'}}},
    ]
    plan = prepare_chain(steps, objective='Find the centre of a reviewed buffer')
    check('a Processing chain inspects real inputs and its earlier-output dependency without making layers',
          set(project.mapLayers()) == before and plan['steps'][0]['inputs'][0]['layer'] == point.id()
          and plan['steps'][1]['verification'] == 'linked_inputs_pending')
    encoded = json.dumps(steps[1]['parameters']['INPUT'])
    text_steps = [steps[0], dict(steps[1], parameters={'INPUT': encoded})]
    check('a JSON-encoded link has the same Processing chain signature as the corresponding object',
          prepare_chain(text_steps)['signature'] == plan['signature'])
    listed_input = dict(steps[0], parameters=dict(steps[0]['parameters'], INPUT=[point.name()]))
    check('a one-element list naming a project layer gives the same review for a single-layer chain input',
          prepare_chain([listed_input, steps[1]])['signature'] == plan['signature'])
    homonym.setName(encoded)
    check('a layer named like a JSON link remains a direct Processing input',
          prepare_chain(text_steps)['steps'][1]['inputs'][0]['layer'] == homonym.id())
    homonym.setName('Reviewed buffer')
    check('a Processing chain refuses future outputs and non-layer connections',
          'earlier' in refuses(prepare_chain, list(reversed(steps)))
          and 'cannot take' in refuses(prepare_chain, [steps[0], dict(steps[1], parameters={
              'INPUT': point.id(), 'ALL_PARTS': {'step': 'buffer', 'output': 'OUTPUT'}})]))
    bad_link = dict(steps[1], parameters={'INPUT': {'step': 'buffer', 'output': 'buffer'}})
    check('an invalid output link quotes the exact enabled output key and step id',
          '"step": "buffer", "output": "OUTPUT"' in refuses(prepare_chain, [steps[0], bad_link]))
    native = QgsApplication.processingRegistry().providerById('native')
    native.refreshAlgorithms()
    check('reloading a provider requires a reviewed Processing chain to be checked again',
          'changed' in refuses(reviewed, plan))
    plan = prepare_chain(steps, objective=plan['objective'])

    host = QToolBox()
    api = FilterMatePublicAPI(None)
    chat = AgentChatController(lambda page: host.addItem(page, 'AGENT'), SimpleNamespace(get_public_api=lambda: api), host)
    chat._posture = 'act'
    answer = propose(chat, {'steps': steps, 'objective': plan['objective'], 'algorithm_id': steps[0]['algorithm_id'],
                            'parameters': steps[0]['parameters']})
    check('the chat tool shows the entire chain without running it', answer['proposed'] and len(answer['steps']) == 2
          and set(project.mapLayers()) == before)
    chain_tool = next(spec for spec in chat_tools() if spec.name == 'propose_processing_chain')
    executor = ToolExecutor((chain_tool,), {chain_tool.name: chat._propose_processing_tool})
    chain = {'steps': steps, 'objective': plan['objective']}
    refused_fields = executor.execute(ToolCallPart('wrong', chain_tool.name, dict(chain, service_area={})))
    refused_layout = executor.execute(ToolCallPart('layout', chain_tool.name, dict(chain, layout_name='Unrequested')))
    result = executor.execute(ToolCallPart('prepare', chain_tool.name, chain))
    text_result = executor.execute(ToolCallPart('prepare_text', chain_tool.name, dict(chain, steps=text_steps)))
    check('the dedicated chain tool reviews both steps and rejects fields of another operation',
          refused_fields.is_error and 'service_area' in refused_fields.content
          and refused_layout.is_error and 'layout_name' in refused_layout.content
          and not result.is_error and json.loads(result.content) == answer
          and not text_result.is_error and json.loads(text_result.content) == answer
          and set(project.mapLayers()) == before)

    def review():
        dialog = QApplication.activeModalWidget()
        dialog.forms[0]._names['OUTPUT'].setText('Reviewed buffer')
        dialog._validate()
        if dialog.revised is None:
            dialog.reject()

    try:
        inspected = []

        def inspect_read_only():
            dialog = QApplication.activeModalWidget()
            box = dialog.findChild(QDialogButtonBox)
            inspected.append(dialog.forms[0]._names['OUTPUT'].isReadOnly()
                             and not any(box.buttonRole(button) == QDialogButtonBox.ButtonRole.AcceptRole
                                         for button in box.buttons()))
            dialog.reject()

        chat._posture = 'respond'
        QTimer.singleShot(0, inspect_read_only)
        _review(chat, None, plan, chat._memory_generation)
        check('Answer shows the proposed chain in read-only review without running it',
              inspected == [True] and set(project.mapLayers()) == before)
        chat._posture = 'act'
        QTimer.singleShot(0, review)
        _review(chat, None, plan, chat._memory_generation)
        runs = [for_layer(project.mapLayer(layer_id)) for layer_id in set(project.mapLayers()) - before]
        assert len(runs) == 2, runs
        buffered = next(row for row in runs if row['algorithm_id'] == 'native:buffer')
        center = next(row for row in runs if row['algorithm_id'] == 'native:centroids')
        actual = buffered['layers'][0]['layer_id']
        output = project.mapLayer(center['layers'][0]['layer_id'])
        check('the Agent runs reviewed steps in order and binds the actual output despite a project homonym',
              center['inputs'][0]['layer'] == actual and actual != homonym.id()
              and buffered['layers'][0]['name'] == 'Reviewed buffer' and output.featureCount() == 1)
        check('the saved steps retain Processing destination keys for an exact recipe replay',
              chat._last_steps[0]['made'][0]['output'] == 'OUTPUT'
              and chat._last_steps[1]['arguments']['parameters']['INPUT'] == actual)
        first_run_layers = set(project.mapLayers())
        assert chat._run_steps({'id': 'chain-replay', 'name': 'Replay', 'steps': chat._last_steps})
        replayed = [for_layer(project.mapLayer(layer_id)) for layer_id in set(project.mapLayers()) - first_run_layers]
        new_buffer = next(row['layers'][0]['layer_id'] for row in replayed if row['algorithm_id'] == 'native:buffer')
        new_center = next(row for row in replayed if row['algorithm_id'] == 'native:centroids')
        check('replaying the recipe binds the newly produced layer while the earlier results are still open',
              actual != new_buffer and new_center['inputs'][0]['layer'] == new_buffer)
        for layer_id in set(project.mapLayers()) - before:
            project.removeMapLayer(layer_id)
        answers = iter([True, False])
        chat._posture = 'propose'
        chat._card_questions = False
        chat._ask_user = lambda *_: next(answers)
        QTimer.singleShot(0, review)
        _review(chat, None, plan, chat._memory_generation)
        remaining = set(project.mapLayers()) - before
        check('declining a dependent step preserves and records exactly the first Processing layer',
              len(remaining) == 1 and len(chat._last_steps) == 1
              and chat._last_steps[0]['made'][0]['id'] in remaining)
        for layer_id in remaining:
            project.removeMapLayer(layer_id)
        answers = iter([True, False])

        def change_mode(*_):
            if not next(answers):
                chat._on_posture_changed('respond')
            return True

        chat._ask_user = change_mode
        QTimer.singleShot(0, review)
        _review(chat, None, plan, chat._memory_generation)
        check('a change to Answer while confirming a dependent step stops before that step',
              chat._posture == 'respond' and len(set(project.mapLayers()) - before) == 1
              and len(chat._last_steps) == 1)
        for layer_id in set(project.mapLayers()) - before:
            project.removeMapLayer(layer_id)
        chat._posture = 'act'
        proposed_map = propose(chat, {'steps': steps, 'objective': 'Map the last output', 'layout_name': 'Chain map'})
        check('a chat proposal can include the map without creating either its layers or its layout',
              proposed_map['layout_name'] == 'Chain map' and set(project.mapLayers()) == before
              and project.layoutManager().layoutByName('Chain map') is None)
        map_plan = prepare_chain(steps, layout_name='Chain map')

        def rename_map():
            dialog = QApplication.activeModalWidget()
            dialog.forms[-1]._layout_name.setText('Reviewed chain map')
            dialog._validate()
            if dialog.revised is None:
                dialog.reject()

        QTimer.singleShot(0, rename_map)
        _review(chat, None, map_plan, chat._memory_generation)
        layout = project.layoutManager().layoutByName('Reviewed chain map')
        mapped = [item for item in layout.items() if isinstance(item, QgsLayoutItemMap)] if layout is not None else []
        last_output = chat._last_steps[1]['made'][0]['id']
        check('the reviewed map name and final output are recorded in the layout and recipe',
              len(mapped) == 1 and [layer.id() for layer in mapped[0].layers()] == [last_output]
              and chat._last_steps[2]['arguments']['extent_layer'] == last_output
              and project.layoutManager().layoutByName('Chain map') is None)
        check('reopening a reviewed proposal with the same layout name detects the current conflict',
              'already has a layout' in refuses(prepare_chain, steps, layout_name='Reviewed chain map'))
        check('an invalid layout title is caught in the proposal before any additional layers are made',
              'never closed' in refuses(prepare_chain, steps, layout_name='Incomplete title [%'))
        project.layoutManager().removeLayout(layout)
    finally:
        chat.shutdown()
        host.close()
        for layer_id in (set(project.mapLayers()) - before) | {point.id(), homonym.id()}:
            project.removeMapLayer(layer_id)


def catalogue_file_check():
    import json
    import struct
    from urllib.parse import parse_qs, urlsplit

    from filter_mate.adapters.agent import processing_trace, source_metadata
    from filter_mate.adapters.public_api import file_availability, project_control, work_area
    from filter_mate.adapters.public_api.processing_tools import run_algorithm
    from filter_mate.core.agent.open_data import RemoteFile
    from filter_mate.core.agent.messages import ToolCallPart, ToolResultPart
    from filter_mate.core.agent.tool_catalog import chat_tools
    from filter_mate.core.agent.tool_executor import ToolExecutor
    from filter_mate.filtermate_api.accessors.qgis import QGISFilterMateAccessor
    from filter_mate.filtermate_api.agent_tools import build_handlers
    from filter_mate.ui.controllers.agent_chat_controller import AgentChatController
    from filter_mate.ui.controllers.agent_processing import _markdown_report

    project = QgsProject.instance()
    url = 'https://catalogue.example.org/files/stops.geojson'
    area = [4.99, 47.23, 5.03, 47.27]
    payload = {'data': [{'id': 'tram-stops', 'title': 'Tram stops', 'license': 'Licence Ouverte',
                         'resources': [{'url': url, 'format': 'geojson'}]}]}
    features = [{'type': 'Feature', 'properties': {'code': index, 'old_zone': 'reference value'},
                 'geometry': {'type': 'Point', 'coordinates': point}}
                for index, point in enumerate(([4.9, 47.1], [5.01, 47.25], [5.08, 47.4]))]
    content = json.dumps({'type': 'FeatureCollection', 'features': features}).encode()
    reply = SimpleNamespace(status=200, content=content, headers={'content-type': 'application/geo+json'})
    before = set(project.mapLayers())
    accessor = QGISFilterMateAccessor(None, None)
    executor = ToolExecutor(chat_tools(), build_handlers(accessor, work, platforms=('datagouv', 'opendatasoft')))
    with patch.object(project_control, '_json_answer', return_value=payload):
        catalogue = executor.execute(ToolCallPart('search', 'search_datasets', {'platform': 'datagouv', 'query': 'tram'}))
    assert not catalogue.is_error, catalogue.content
    dataset, = json.loads(catalogue.content)['datasets']
    resource, = dataset['resources']
    scope = {'platform': 'datagouv', 'dataset_id': dataset['id'], 'area': area}
    with patch.object(project_control, '_probe', return_value=(url, RemoteFile('stops.geojson', False, len(content)))), \
            patch.object(file_availability, 'fetch', return_value=reply) as requested:
        missing_url = executor.execute(ToolCallPart('missing', 'check_dataset_file', scope))
        wrong_id = executor.execute(ToolCallPart('wrong', 'check_dataset_file', dict(scope, dataset_id='other', resource_url=url)))
        check('the chat file check requires the URL and the matching dataset before downloading',
              missing_url.is_error and '$.resource_url: required' in missing_url.content and wrong_id.is_error
              and 'exact dataset identifier' in wrong_id.content and not requested.called)
        sampled = executor.execute(ToolCallPart('sample', 'check_dataset_file', dict(scope, resource_url=resource['url'])))
        assert not sampled.is_error, sampled.content
        check_data = json.loads(sampled.content)
        empty = project_control.search_open_data('tram-stops', area=[4.985, 47.15, 4.995, 47.19], resource_url=url)
        outside = project_control.search_open_data('tram-stops', area=[2.2, 48.8, 2.4, 48.9], resource_url=url)
        partial = project_control.search_open_data('tram-stops', area=[4.99, 47.23, 5.17, 47.27], resource_url=url)
    row, = check_data['datasets']
    observed = row['availability']
    check('a catalogue file check reads a feature on the requested area and leaves the project and source cache intact',
          observed['status'] == 'sample_readable' and observed['features_read'] == 1
          and observed['bounds_relation'] == 'within' and observed['observed_bounds'] == [4.9, 47.1, 5.08, 47.4]
          and row['metadata']['requested_bbox'] == area and row['metadata']['licence'] == 'Licence Ouverte'
          and 'requested_bbox' not in source_metadata.candidate(url)['metadata'] and set(project.mapLayers()) == before
          and all(call.args == (url,) and 'body' not in call.kwargs for call in requested.call_args_list))
    check('a file envelope around an empty area is distinct from an area outside the envelope',
          empty['datasets'][0]['availability']['status'] == 'empty_in_scope'
          and outside['datasets'][0]['availability']['status'] == 'outside')
    check('a readable feature may come from a file covering only part of the area',
          partial['datasets'][0]['availability']['status'] == 'sample_readable'
          and partial['datasets'][0]['availability']['bounds_relation'] == 'partial')
    detail = AgentChatController._catalogue_check_detail(ToolResultPart('partial', json.dumps(partial)))
    check('the file check action shows the sampled feature, checked area and partial bounds',
          'Sampled features (1)' in detail and 'File bounds cover part of the area' in detail
          and '4.99, 47.23, 5.17, 47.27' in detail)

    with patch.object(project_control, '_json_answer', return_value=payload) as requested:
        candidate, = project_control.search_open_data('tram', area=area)['datasets']
    check('an area on an open-data search lists unchecked files and stays out of the catalogue query',
          candidate['availability']['status'] == 'not_checked' and candidate['metadata']['requested_bbox'] == area
          and all(str(value) not in requested.call_args.args[1] for value in area))

    old = {'data': [{'id': 'roads-2023', 'title': 'Roads of Dijon',
                    'temporal_coverage': {'start': '2023-01-01', 'end': '2023-12-31'}, 'last_modified': '2025-01-01'}]}
    with patch.object(project_control, '_json_answer', side_effect=(old, {'error': 'catalogue unavailable'})) as asked:
        comparison = executor.execute(ToolCallPart('compare', 'search_datasets', {
            'platform': 'datagouv', 'query': 'roads Dijon', 'limit': 4,
            'fallback': {'platform': 'opendatasoft', 'year': 2025}}))
    assert not comparison.is_error, comparison.content
    sent = [parse_qs(urlsplit(call.args[1]).query) for call in asked.call_args_list]
    result = json.loads(comparison.content)
    detail = AgentChatController._catalogue_year_detail(comparison)
    check('the chat uses identical keywords for a year fallback and retains a failed second search as unverified',
          sent == [{'q': ['roads Dijon 2025'], 'page_size': ['4']}, {'where': ['"roads Dijon 2025"'], 'limit': ['4']}]
          and result['primary']['status'] == 'no_match_in_results' and result['fallback']['status'] == 'unavailable'
          and result['datasets'][0]['metadata']['end'] == '2023-12-31'
          and 'datagouv · Declared dates in 2023' in detail
          and 'opendatasoft · Catalogue unavailable, year 2025 unverified' in detail and set(project.mapLayers()) == before)

    ckan_platform = 'catalogue.example.org'
    ckan_executor = ToolExecutor(chat_tools(), build_handlers(
        accessor, work, extra_domains=f'{ckan_platform}:ckan', platforms=('datagouv', ckan_platform)))
    periods = [{'start': '2023-02', 'end': '2023-11'}, {'start': '2025-02', 'end': '2025-11'}]
    ckan_url = f'https://{ckan_platform}/files/roads.gpkg'
    ckan = {'success': True, 'result': {'results': [
        {'name': 'roads-history', 'title': 'Roads of Dijon, history', 'temporal_coverage': periods,
         'resources': [{'url': ckan_url, 'format': 'gpkg'}]},
        {'name': 'roads-2025', 'title': 'Roads of Dijon, 2025', 'temporal_coverage': [periods[1]]},
    ]}}
    with patch.object(project_control, '_json_answer', side_effect=(old, ckan)) as asked:
        comparison = ckan_executor.execute(ToolCallPart('compare-ckan', 'search_datasets', {
            'platform': 'datagouv', 'query': 'roads Dijon', 'limit': 4,
            'fallback': {'platform': ckan_platform, 'year': 2025}}))
    assert not comparison.is_error, comparison.content
    result = json.loads(comparison.content)
    detail = AgentChatController._catalogue_year_detail(comparison)
    cached_source = source_metadata.candidate(ckan_url)
    report_source, = processing_trace.report_sources([cached_source])
    check('a CKAN fallback distinguishes an annual edition from a dataset with disjoint periods',
          parse_qs(urlsplit(asked.call_args_list[1].args[1]).query)['q'] == ['roads Dijon 2025']
          and result['primary']['status'] == 'no_match_in_results'
          and result['fallback']['status'] == 'declared_year'
          and result['fallback']['returned_periods'] == ['2023', '2025']
          and [(row['id'], row['year_status']) for row in result['datasets']] == [
              ('roads-2025', 'declared_year'), ('roads-2023', 'outside_requested_year'),
              ('roads-history', 'year_unverified')]
          and cached_source['metadata']['temporal_coverage'] == report_source['metadata']['temporal_coverage'] == periods
          and f'{ckan_platform} · Declared dates in 2025' in detail and set(project.mapLayers()) == before)

    with patch.object(project_control, '_probe', return_value=(url, RemoteFile('stops.geojson', False,
                                                                               file_availability.MAX_BYTES + 1))), \
            patch.object(file_availability, 'fetch') as requested:
        large = project_control.search_open_data('tram-stops', area=area, resource_url=url)
    check('a catalogue file over the check limit is reported before downloading it',
          large['datasets'][0]['availability']['status'] == 'over_limit' and not requested.called)

    def download(_url, **kwargs):
        kwargs['sink'](content)
        return reply

    with patch.object(project_control, '_probe', return_value=(url, RemoteFile('stops.geojson', False, len(content)))), \
            patch.object(project_control, 'resolved_problem', return_value=''), \
            patch.object(project_control, 'fetch', side_effect=download):
        added = project_control.add_layer(url)
    record, = source_metadata.sources_of(project.mapLayer(added['layer_id']))
    check('an acquired catalogue file keeps the dataset identity and licence with its actual download mode',
          record['id'] == 'tram-stops' and record['platform'] == 'datagouv' and record['file_access'] == 'download'
          and record['metadata']['licence'] == 'Licence Ouverte' and record['accessed']
          and 'replacement_source' not in added)
    project.removeMapLayer(added['layer_id'])

    with patch.object(project_control, '_probe', return_value=(url, RemoteFile('stops.geojson', False, len(content)))), \
            patch.object(file_availability, 'fetch', return_value=reply):
        original = project_control.search_open_data('tram-stops', area=area, resource_url=url)
    schema = original['datasets'][0]['availability']['vector_schema']
    check('a file preview records field definitions and geometry without including feature values',
          schema['geometry'] == 'Point' and set(schema['fields']) == {'code', 'old_zone'}
          and 'reference value' not in json.dumps(original) and set(project.mapLayers()) == before)

    vector_url = 'https://alternate.example.org/files/tracks.geojson'
    sibling_url = 'https://alternate.example.org/files/stops.geojson'
    vector_data = json.dumps({'type': 'FeatureCollection', 'features': [{
        'type': 'Feature', 'properties': {'code': 'sample-alternative-value', 'route': 'branch'},
        'geometry': {'type': 'LineString', 'coordinates': [[5.005, 47.24], [5.015, 47.26]]},
    }]}).encode()
    extra_domains = 'alternate.example.org:datagouv'
    source_platform = 'alternate.example.org'
    vector_catalogue = {'data': [{'id': 'tram-tracks', 'resources': [
        {'url': vector_url, 'format': 'geojson'}, {'url': sibling_url, 'format': 'geojson'}]}]}
    with patch.object(project_control, '_json_answer', side_effect=[payload, vector_catalogue]):
        project_control.search_open_data('tram stops')
        project_control.search_open_data('tram tracks', platform=source_platform, extra_domains=extra_domains)

    def check_replacement_file(identifier, address, filename, data, bounds):
        download = SimpleNamespace(status=200, content=data, headers={'content-type': 'application/octet-stream'})
        with patch.object(project_control, '_probe', return_value=(address, RemoteFile(filename, False, len(data)))), \
                patch.object(file_availability, 'fetch', return_value=download):
            result = project_control.search_open_data(identifier, platform=source_platform, extra_domains=extra_domains,
                                                      area=bounds, resource_url=address)
        return result['datasets'][0]['availability']

    def card(address, reference_id, kind):
        host = SimpleNamespace(_catalogue_sources=({}, extra_domains))
        call = ToolCallPart('replace', 'add_layer', {
            'source': address, 'kind': kind, 'fallback_from': {'platform': 'datagouv', 'id': reference_id},
        })
        with patch.object(project_control, '_probe') as probe:
            text = AgentChatController._source_confirmation_text(host, call)
        assert not probe.called
        return text

    inspection = check_replacement_file('tram-tracks', vector_url, 'tracks.geojson', vector_data, area)
    check_replacement_file('tram-tracks', sibling_url, 'stops.geojson', content, area)
    vector_card = card(vector_url, 'tram-stops', 'vector')
    sibling_card = card(sibling_url, 'tram-stops', 'vector')
    check('the vector confirmation compares the exact selected file even after checking a sibling file',
          'Vector geometry · Point → LineString' in vector_card and 'Vector geometry · Point → Point' in sibling_card
          and 'Vector fields · added route · removed old_zone · changed type code' in vector_card
          and f'File checks before acquisition · {original["datasets"][0]["availability"]["checked_at"]} → '
              f'{inspection["checked_at"]}' in vector_card
          and 'Vector geometry' not in card(vector_url, 'tram-stops', 'raster')
          and set(project.mapLayers()) == before)
    with patch.object(project_control, '_probe', return_value=(
            vector_url, RemoteFile('tracks.geojson', False, file_availability.MAX_BYTES + 1))):
        project_control.search_open_data('tram-tracks', platform=source_platform, extra_domains=extra_domains,
                                         area=area, resource_url=vector_url)
    check('an unavailable recheck clears the approval evidence for that file only',
          'File checks before acquisition' not in card(vector_url, 'tram-stops', 'vector')
          and 'Vector geometry · Point → Point' in card(sibling_url, 'tram-stops', 'vector'))

    def download_vector(_url, **kwargs):
        kwargs['sink'](vector_data)
        return reply

    with patch.object(project_control, '_probe', return_value=(vector_url, RemoteFile('tracks.geojson', False, len(vector_data)))), \
            patch.object(project_control, 'resolved_problem', return_value=''), \
            patch.object(project_control, 'fetch', side_effect=download_vector):
        replacement = project_control.add_layer(vector_url, fallback_from={'platform': 'datagouv', 'id': 'tram-stops'})
    vector = project.mapLayer(replacement['layer_id'])
    vector_record, = source_metadata.sources_of(vector)
    vector_comparison = vector_record['catalogue_fallback']
    check('acquiring a vector replacement compares its actual geometry, added, missing and retyped fields',
          vector_comparison['bbox'] == area
          and vector_comparison['vector_schema'] == {'status': 'different', 'reference_geometry': 'Point',
                                                'acquired_geometry': 'LineString', 'fields_added': ['route'],
                                                'fields_removed': ['old_zone'], 'field_types_changed': ['code']}
          and vector_comparison['reference']['vector_preview']['bbox'] == area)
    check('the vector comparison distinguishes a matching schema from an unverified replacement',
          source_metadata.catalogue_comparison(vector_comparison, {}, schema=schema)['vector_schema']['status'] == 'equal'
          and source_metadata.catalogue_comparison(vector_comparison, {})['vector_schema'] == {'status': 'unverified'})
    answer = run_algorithm('native:buffer', {'INPUT': vector.id(), 'DISTANCE': 0.001}, record_trace=True)
    report = processing_trace.report_payload(processing_trace.find(answer['trace_id']))
    encoded = json.dumps(report)
    markdown = _markdown_report(report, encoded)
    check('the vector replacement evidence survives Processing in the JSON report',
          report['sources'] == [vector_record] and 'sample-alternative-value' not in encoded)
    check('the Markdown report describes the vector schema and the limit of the comparison',
          'Vector geometry · Point → LineString' in markdown
          and r'Vector fields · added route · removed old\_zone · changed type code' in markdown
          and 'Feature values were not compared.' in markdown)
    project.removeMapLayers(list(set(project.mapLayers()) - before))

    from qgis.core import QgsCoordinateReferenceSystem

    tif = work / 'catalogue-file-evidence.tif'
    raster = gdal.GetDriverByName('GTiff').Create(str(tif), 2, 2, 1, gdal.GDT_Float32)
    raster.SetGeoTransform((5.0, 0.01, 0, 47.26, 0, -0.01))
    raster.SetProjection(QgsCoordinateReferenceSystem('EPSG:4326').toWkt())
    band = raster.GetRasterBand(1)
    band.SetNoDataValue(-9999)
    band.WriteRaster(0, 0, 2, 2, struct.pack('ffff', 5, -9999, 0, -9999))
    band = raster = None
    observed_pixel = file_availability._inspect_layer(str(tif), work_area.resolve(area=[5.001, 47.251, 5.009, 47.259]))
    nodata = file_availability._inspect_layer(str(tif), work_area.resolve(area=[5.011, 47.251, 5.019, 47.259]))
    check('a file check distinguishes a valid raster pixel from an in-bounds NoData sample',
          observed_pixel['status'] == 'sample_readable' and observed_pixel['pixels_read'] == 1
          and nodata['status'] == 'no_valid_sample' and nodata['bounds_relation'] == 'within')

    reference_url = 'https://catalogue.example.org/files/elevation.tif?edition=initial'
    replacement_url = 'https://alternate.example.org/files/elevation.tif'
    compared = [5.001, 47.251, 5.009, 47.259]
    reference = {'id': 'earlier-grid', 'resources': [{'url': reference_url, 'format': 'geotiff'}]}
    alternative = {'id': 'new-grid', 'resources': [{'url': replacement_url, 'format': 'geotiff'}]}
    with patch.object(project_control, '_json_answer', side_effect=[
        {'data': [reference]}, {'data': [alternative]}, {'data': [reference]},
    ]):
        project_control.search_open_data('elevation')
        project_control.search_open_data('elevation', platform='alternate.example.org', extra_domains=extra_domains)
        reference_bytes = tif.read_bytes()
        reply = SimpleNamespace(status=200, content=reference_bytes, headers={'content-type': 'image/tiff'})
        with patch.object(project_control, '_probe', return_value=(
            reference_url, RemoteFile('earlier.tif', False, len(reference_bytes)),
        )), patch.object(file_availability, 'fetch', return_value=reply):
            preview = project_control.search_open_data('earlier-grid', area=compared, resource_url=reference_url)
        project_control.search_open_data('elevation')
    preview = preview['datasets'][0]['availability']
    check('an exact raster preflight includes native pixel dimensions without adding a layer',
          all(abs(size - 0.01) < 1e-10 for size in preview['grid_observation']['pixel_size'])
          and set(project.mapLayers()) == before)
    check_replacement_file('new-grid', replacement_url, 'new.tif', reference_bytes, compared)
    raster_card = card(replacement_url, 'earlier-grid', 'raster')
    check('raster confirmation compares measurements in cached files without acquiring the replacement',
          'File checks before acquisition' in raster_card and 'Measured pixel dimensions match.' in raster_card
          and 'Measured pixel dimensions changed.' not in raster_card and set(project.mapLayers()) == before)

    finer = work / 'catalogue-file-evidence-finer.tif'
    raster = gdal.GetDriverByName('GTiff').Create(str(finer), 1, 2, 1, gdal.GDT_Float32)
    raster.SetGeoTransform((5.0, 0.005, 0, 47.26, 0, -0.005))
    raster.SetProjection(QgsCoordinateReferenceSystem('EPSG:4326').toWkt())
    raster.GetRasterBand(1).Fill(5)
    raster = None
    finer_bytes = finer.read_bytes()

    def download_finer(_url, **kwargs):
        kwargs['sink'](finer_bytes)
        return SimpleNamespace(status=200, headers={'content-type': 'image/tiff'})

    acquisition = ToolExecutor(chat_tools(), build_handlers(accessor, work, allow_remote_sources=True))
    with patch.object(project_control, '_probe', return_value=(
        replacement_url, RemoteFile('new.tif', False, len(finer_bytes)),
    )), patch.object(project_control, 'resolved_problem', return_value=''), \
            patch.object(project_control, 'fetch', side_effect=download_finer):
        result = acquisition.execute(ToolCallPart('load-grid', 'add_layer', {
            'source': replacement_url, 'kind': 'raster', 'fallback_from': {'platform': 'datagouv', 'id': 'earlier-grid'},
        }))
    assert not result.is_error, result.content
    loaded = json.loads(result.content)
    grid = project.mapLayer(loaded['layer_id'])
    source, = source_metadata.sources_of(grid)
    comparison = source['catalogue_fallback']
    check('a raster replacement reports its changed pixel dimensions and reduced observed bounds',
          set(project.mapLayers()) == before | {grid.id()} and comparison['bbox'] == compared
          and comparison['coverage'] == {'reference': 'unknown', 'acquired': 'unknown'}
          and comparison['raster_grid'] == {'resolution': 'different',
                                            'coverage': {'reference': 'within', 'acquired': 'partial'}}
          and comparison['reference']['raster_preview']['checked_at'] == preview['checked_at']
          and comparison['reference']['raster_preview']['grid']['pixel_size'] == preview['grid_observation']['pixel_size']
          and all(abs(size - 0.005) < 1e-10 for size in source['grid_observation']['pixel_size']))
    detail = AgentChatController._replacement_result_detail(result)
    check('the acquisition gives the model and the action card the actual replacement measurements immediately',
          loaded['replacement_source'] == source and 'Measured pixel dimensions changed.' in detail
          and 'File checks before acquisition' not in detail and 'edition=initial' not in result.content)
    different_crs = dict(source['grid_observation'], crs='EPSG:3857', map_unit='meters')
    check('native pixel dimensions in different coordinate systems are not compared as a ratio',
          source_metadata.catalogue_comparison(comparison, source.get('metadata'), grid=different_crs)
          ['raster_grid']['resolution'] == 'different_crs')
    answer = run_algorithm('native:rasterlayerstatistics', {'INPUT': grid.id(), 'BAND': 1}, record_trace=True)
    report = processing_trace.report_payload(processing_trace.find(answer['trace_id']))
    encoded = json.dumps(report)
    markdown = _markdown_report(report, encoded)
    check('the actual Processing report retains the checked reference, acquired grid and extent comparison',
          report['sources'] == [source] and 'Measured pixel dimensions changed.' in markdown
          and 'File checks before acquisition' not in markdown
          and 'Within bounds → Partial overlap' in markdown and 'edition=initial' not in markdown)
    project.removeMapLayer(grid.id())


def catalogue_fallback_check():
    import json
    from types import MethodType
    from qgis.core import QgsCoordinateReferenceSystem, QgsRectangle
    from filter_mate.adapters.agent import processing_trace, source_metadata
    from filter_mate.adapters.agent.call_checks import CallChecks
    from filter_mate.adapters.public_api import project_control, wfs_catalog, work_area
    from filter_mate.adapters.public_api.processing_tools import run_algorithm
    from filter_mate.core.agent.messages import ToolCallPart, ToolResultPart
    from filter_mate.core.agent.open_data import RemoteFile, resolve_platform
    from filter_mate.core.agent.permissions import ASK, RUN, PermissionPolicy
    from filter_mate.core.agent.tool_catalog import chat_tools
    from filter_mate.core.agent.tool_executor import ToolExecutor
    from filter_mate.filtermate_api.accessors.qgis import QGISFilterMateAccessor
    from filter_mate.ui.controllers import agent_card_texts
    from filter_mate.ui.controllers.agent_chat_controller import AgentChatController
    from filter_mate.ui.controllers.agent_processing import _markdown_report

    project = QgsProject.instance()
    before = set(project.mapLayers())
    opts = {'extra_domains': 'alternate.example.org:datagouv'}
    replacement_url = 'https://files.example.org/assets/stops.geojson'
    reference = {'platform': 'datagouv', 'id': 'old-stops', 'bbox': [4.99, 47.23, 5.03, 47.27]}
    earlier = {'id': 'old-stops', 'title': 'Tram stops 2023', 'license': 'CC BY 4.0',
               'last_modified': '2026-03-01', 'page': 'https://catalogue.example.org/datasets/old-stops?token=private',
               'temporal_coverage': {'start': '2023-01-01', 'end': '2023-12-31'}, 'resources': []}
    alternative = {'id': 'current-stops', 'title': 'Tram stops 2025', 'license': 'ODbL',
                   'last_modified': '2026-02-01', 'temporal_coverage': {'start': '2025-01-01', 'end': '2025-12-31'},
                   'resources': [{'url': replacement_url, 'format': 'geojson'}]}
    accessor = QGISFilterMateAccessor(None, None)
    with patch.object(project_control, '_json_answer', side_effect=[{'data': [earlier]}, {'data': [alternative]}]):
        assert accessor.search_open_data('tram').count == 1
        assert accessor.search_open_data('tram', platform='alternate.example.org', **opts).count == 1
    reviewer = SimpleNamespace(_connector_labels={}, _reversibility_text=lambda _: '',
                               _add_layer_kind=lambda _: agent_card_texts.ENABLED_SOURCE,
                               _catalogue_sources=({'tram-reference': 'datagouv', 'service-copy': 'ign_wfs'}, ''),
                               _elevation_label=lambda _: 'Elevation', _population_label=lambda _: 'Population',
                               _osm_tags=lambda _: 'Buildings', _osm_label=lambda _: 'OpenStreetMap',
                               _osm_other_labels=lambda _: [])  # no other server ticked (the card names them: #308)
    reviewer._source_confirmation_text = MethodType(AgentChatController._source_confirmation_text, reviewer)
    kind, base = resolve_platform('ign_wfs')
    source_metadata.remember('ign_wfs', base, kind, [{
        'id': 'fm:keyed', 'metadata': {'bbox': [4.8, 47.1, 5.2, 47.4]},
        'resources': [{'typename': 'fm:keyed', 'format': 'wfs'}]}])
    earlier_alias = dict(reference, platform='tram-reference')
    with patch.object(project_control, '_json_answer') as catalogue_query, \
            patch.object(project_control, '_probe') as probe, patch.object(wfs_catalog, 'open_layer') as open_layer:
        file_call = ToolCallPart('f', 'add_layer', {'source': replacement_url, 'fallback_from': earlier_alias})
        service_call = ToolCallPart('s', 'add_service_layer', {
            'platform': 'service-copy', 'typename': 'fm:keyed', 'fallback_from': earlier_alias,
            'area': '[5, 47.2, 5.1, 47.3]', 'filter': '"num" < 100'})
        file_card = AgentChatController._confirm_text_of(reviewer, file_call)
        service_card = AgentChatController._confirm_text_of(reviewer, service_call)
        check('approval shows both cached identities, the declared period change and the comparison area',
              all(text in file_card for text in ('datagouv · old-stops → current-stops',
                  'Declared start date · 2023-01-01 → 2025-01-01', 'Comparison area (EPSG:4326) · 4.99'))
              and 'token=private' not in file_card and set(project.mapLayers()) == before
              and not catalogue_query.called and not probe.called)
        check('service approval distinguishes request coordinates and filter from the comparison area',
              all(text in service_card for text in ('datagouv · old-stops → fm:keyed', 'Declared coverage',
                  'Comparison area (EPSG:4326) · 4.99', 'Service request area (EPSG:4326) · 5.0', 'Service filter · "num" < 100')))
        plain = ToolCallPart('plain', 'add_service_layer', {
            'platform': 'service-copy', 'typename': 'fm:keyed', 'area': [5, 47.2, 5.1, 47.3]})
        check('an ordinary WFS approval shows explicit bounds without opening the service',
              'Service request area (EPSG:4326) · 5.0, 47.2, 5.1, 47.3'
              in AgentChatController._confirm_text_of(reviewer, plain) and not open_layer.called)
        implied = ToolCallPart('view', 'add_service_layer', {'platform': 'service-copy', 'typename': 'fm:keyed'})
        view = (QgsRectangle(4.5, 46, 5, 47), QgsCoordinateReferenceSystem('EPSG:4326'))
        with patch.object(work_area, 'choice', return_value='view'), patch.object(work_area, 'view_extent', return_value=view):
            check('a WFS approval resolves implicit bounds from the work area selected in the panel',
                  'Service request area (EPSG:4326) · 4.5, 46.0, 5.0, 47.0'
                  in AgentChatController._confirm_text_of(reviewer, implied) and not open_layer.called)
            for name in ('add_osm_features', 'add_elevation', 'add_population'):
                raster = name != 'add_osm_features'
                label = 'Requested raster area' if raster else 'Service request area'
                implied = ToolCallPart('view', name, {})
                exact = ToolCallPart('explicit', name, {'area': [5, 47.2, 5.1, 47.3]})
                check(f'{name} approval resolves the chosen area and gives explicit bounds priority',
                      f'{label} (EPSG:4326) · 4.5, 46.0, 5.0, 47.0'
                      in AgentChatController._confirm_text_of(reviewer, implied)
                      and f'{label} (EPSG:4326) · 5.0, 47.2, 5.1, 47.3'
                      in AgentChatController._confirm_text_of(reviewer, exact)
                      and label in AgentChatController._service_result_detail(
                          ToolResultPart('scope', json.dumps({'requested_bbox': [5.1, 47.2, 5.2, 47.3]})), raster=raster))
        with patch.object(project_control, '_held_service_layer', return_value=object()):
            check('a WFS layer already in the project has no new service request area',
                  'Service request area' not in AgentChatController._confirm_text_of(reviewer, plain))
        receipt = {'requested_bbox': [5.1, 47.2, 5.2, 47.3]}
        check('the action keeps the bounds returned by the service tool for the new layer',
              '5.1, 47.2, 5.2, 47.3' in AgentChatController._service_result_detail(
                  ToolResultPart('plain', json.dumps(receipt)))
              and not AgentChatController._service_result_detail(ToolResultPart(
                  'plain', json.dumps(dict(receipt, existing=True)))))
        check_call = CallChecks(lambda: True, lambda: None, reviewer._catalogue_sources)
        tools = tuple(tool for tool in chat_tools() if tool.name in ('add_layer', 'add_service_layer'))

        def unexpected(_arguments):
            raise AssertionError('the backend should not run')

        executor = ToolExecutor(tools, {tool.name: unexpected for tool in tools}, checks=check_call)
        policy = PermissionPolicy()
        policy.set_posture('propose')
        invalid_file = ToolCallPart('bad-f', 'add_layer', dict(file_call.arguments, source=replacement_url + '.invalid'))
        invalid_service = ToolCallPart('bad-s', 'add_service_layer', dict(service_call.arguments, typename='not-listed'))
        check('Propose asks about verified replacements and refuses unknown replacements before asking',
              all(executor.verdict(call, policy) == ASK for call in (file_call, service_call))
              and all(executor.verdict(call, policy) == RUN
                      and 'exact resource' in executor.execute(call).content for call in (invalid_file, invalid_service))
              and set(project.mapLayers()) == before and not catalogue_query.called and not probe.called)
    with patch.object(project_control, '_probe') as probe:
        missing = refuses(project_control.add_layer, replacement_url, fallback_from=dict(reference, id='invented'))
        repeated = refuses(project_control.add_layer, replacement_url,
                           fallback_from={'platform': 'HTTPS://ALTERNATE.EXAMPLE.ORG/', 'id': 'current-stops'})
        invalid = refuses(project_control.add_layer, replacement_url, fallback_from=dict(reference, bbox=[3, 5, 6, 4]))
        check('a replacement needs two distinct known catalogue entries and a usable comparison area before network access',
              'earlier dataset' in missing and 'different catalogue dataset' in repeated and 'comparison area' in invalid
              and not probe.called and set(project.mapLayers()) == before)

    content = json.dumps({'type': 'FeatureCollection', 'features': [{
        'type': 'Feature', 'properties': {'code': 1}, 'geometry': {'type': 'Point', 'coordinates': [5.01, 47.25]}}]}).encode()

    def download(_url, **kwargs):
        kwargs['sink'](content)
        return SimpleNamespace(status=200, headers={'content-type': 'application/geo+json'})

    with patch.object(project_control, '_probe', return_value=(
            replacement_url, RemoteFile('stops.geojson', False, len(content)))) as probe, \
            patch.object(project_control, 'resolved_problem', return_value=''), \
            patch.object(project_control, 'fetch', side_effect=download) as fetch:
        loaded = accessor.add_layer(replacement_url, fallback_from=reference)
    layer = project.mapLayer(loaded.layer_id)
    source, = accessor.describe_layer(layer.id()).source_records
    compare = source['catalogue_fallback']
    delta = compare['differences']
    check('an explicit replacement loads only the alternative and compares dates, licence and known coverage',
          set(project.mapLayers()) - before == {layer.id()} and probe.call_args.args[0] == replacement_url
          and fetch.call_args.args[0] == replacement_url
          and source['id'] == 'current-stops' and source['accessed'] and source['metadata']['licence'] == 'ODbL'
          and compare['reference']['id'] == 'old-stops' and 'accessed' not in compare['reference']
          and delta['start'] == {'reference': '2023-01-01', 'acquired': '2025-01-01'}
          and delta['updated'] == {'reference': '2026-03-01', 'acquired': '2026-02-01'}
          and delta['licence'] == {'reference': 'CC BY 4.0', 'acquired': 'ODbL'}
          and compare['bbox'] == reference['bbox']
          and compare['coverage'] == {'reference': 'unknown', 'acquired': 'unknown'})
    check('the QGIS accessor returns the acquisition provenance without the private reference query',
          loaded.replacement_source['catalogue_fallback'] == compare
          and 'token=private' not in json.dumps(loaded.replacement_source))
    answer = run_algorithm('native:buffer', {'INPUT': layer.id(), 'DISTANCE': 0.001}, record_trace=True)
    output = project.mapLayer(answer['layers'][0]['layer_id'])
    report = processing_trace.report_payload(processing_trace.for_layer(output))
    cited, = report['sources']
    markdown = _markdown_report(report, json.dumps(report))
    check('the actual Processing output cites both the acquisition and its earlier catalogue reference',
          cited == source and source_metadata.sources_of(output) == [source]
          and 'https://catalogue.example.org/datasets/old-stops' in markdown and 'token=private' not in markdown
          and 'Declared start date · 2023-01-01 → 2025-01-01' in markdown
          and 'Catalogue update · 2026-03-01 → 2026-02-01' in markdown)
    project.removeMapLayers([layer.id(), output.id()])


def imagery_check():
    import json
    import struct
    from osgeo import osr
    from qgis.PyQt.QtWidgets import QComboBox
    from filter_mate.adapters.agent import source_metadata
    from filter_mate.adapters.agent.processing_checks import raster_pixel_coverage
    from filter_mate.adapters.agent.processing_trace import for_layer, report_payload
    from filter_mate.adapters.public_api import imagery_availability
    from filter_mate.adapters.public_api.processing_proposals import prepare, reviewed, revise
    from filter_mate.adapters.public_api.processing_tools import run_algorithm
    from filter_mate.adapters.public_api.project_control import search_imagery
    from filter_mate.filtermate_api.accessors.qgis import QGISFilterMateAccessor
    from filter_mate.processing.provider import FilterMateProcessingProvider
    from filter_mate.ui.controllers.agent_library import LibraryDialog
    from filter_mate.ui.controllers.agent_processing import _markdown_report
    from filter_mate.ui.widgets.agent_processing import ProcessingProposalDialog

    project = QgsProject.instance()
    registry = QgsApplication.processingRegistry()
    dialog = LibraryDialog(SimpleNamespace(panel=QMainWindow(), _memory_generation=1))
    dialog.kind.setCurrentIndex(dialog.kind.findData('skill'))
    dialog.query.setText('filtermate:ndvi')
    check('search finds the declared NDVI algorithm and shows that its provider is missing',
          dialog.rows.count() == 1 and 'filtermate:ndvi · Not registered' in dialog.details.toPlainText())
    if registry.providerById('filtermate') is None:
        registry.addProvider(FilterMateProcessingProvider())
    dialog._show()
    check('the skill shows the NDVI algorithm as available after the provider registers',
          'filtermate:ndvi · Available to the Agent' in dialog.details.toPlainText())
    dialog.deleteLater()
    crs = osr.SpatialReference()
    crs.ImportFromEPSG(2154)

    def raster(name, values, origin=700000):
        path = str(work / (name + '.tif'))
        dataset = gdal.GetDriverByName('GTiff').Create(path, 3, 1, 1, gdal.GDT_Float32)
        dataset.SetGeoTransform((origin, 10, 0, 6600000, 0, -10))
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
                    'raster:bands': [{'scale': 1, 'offset': 0, 'spatial_resolution': resolution}]}
              for key, resolution in (('red', 10), ('nir', 20))}
    payload = {'features': [{'id': 'example-scene', 'collection': 'sentinel-2-l2a', 'assets': assets, 'bbox': [0, 0, 10, 10],
                            'geometry': {'type': 'Polygon', 'coordinates': [[[0, 0], [10, 0], [0, 10], [0, 0]]]},
                            'properties': {'earthsearch:boa_offset_applied': False}}]}
    with patch('filter_mate.adapters.public_api.project_control._json_answer', return_value=payload):
        missed = search_imagery([6, 6, 9, 9])['datasets'][0]['metadata']
        scenes = search_imagery([4, 4, 8, 7])['datasets']
    check('STAC search distinguishes a partial or absent footprint even inside the bounding box',
          missed['extent_relation'] == scenes[0]['metadata']['extent_relation'] == 'within'
          and missed['footprint_relation'] == 'outside' and scenes[0]['metadata']['footprint_relation'] == 'partial')
    full = {'type': 'Polygon', 'coordinates': [[[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]]}
    outside = {'type': 'Polygon', 'coordinates': [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]]}
    ordered = []
    for label, geometry, box in (
            ('partial', payload['features'][0]['geometry'], [0, 0, 10, 10]),
            ('outside', outside, [0, 0, 1, 1]), ('global', None, [-180, -90, 180, 90]),
            ('full-first', full, [0, 0, 10, 10]), ('bbox-only', None, [0, 0, 10, 10]),
            ('full-second', full, [0, 0, 10, 10])):
        band = dict(assets['red'], href=f'{base}/{label}.tif')
        ordered.append(dict(payload['features'][0], id=label, assets={'red': band}, geometry=geometry, bbox=box))
    with patch('filter_mate.adapters.public_api.project_control._json_answer', return_value={'features': ordered}):
        ranked = search_imagery([4, 4, 8, 7], limit=6)['datasets']
    check('STAC ranks the evidence of coverage and retains catalogue order for equivalent candidates',
          [scene['id'] for scene in ranked] == ['full-first', 'full-second', 'bbox-only', 'partial', 'global', 'outside'])
    catalogue_item = dict(ordered[3], id='original-product', assets={
        'B04_10m': {'href': 's3://eodata/product/B04.jp2', 'type': 'image/jp2'},
        'B08_10m': {'href': 's3://eodata/product/B08.jp2', 'type': 'image/jp2'},
    }, properties={'datetime': '2026-05-08T10:36:51Z', 'gsd': 20},
        links=[{'rel': 'self', 'href': f'{base}/items/original-product?token=private'}])
    with patch('filter_mate.adapters.public_api.project_control._json_answer',
               return_value={'features': [catalogue_item]}) as request:
        found = QGISFilterMateAccessor(None, None).search_imagery(
            bbox=[4, 4, 8, 7], platform='copernicus_dataspace', extra_domains='')
    candidate, = found.catalogue_only
    check('STAC shows identified scenes with unsupported formats as catalogue references',
          found.count == 0 and found.datasets == [] and candidate['id'] == 'original-product'
          and candidate['resources'] == [] and candidate['page'] == f'{base}/items/original-product'
          and candidate['metadata']['footprint_relation'] == 'within'
          and request.call_args.args[1] == 'https://stac.dataspace.copernicus.eu/v1/search')
    search_options = {'bbox': [4, 4, 8, 7], 'start': '2026-05-01', 'end': '2026-05-10', 'max_cloud': 20,
                      'platform': 'copernicus_dataspace', 'fallback_platform': 'earth_search', 'extra_domains': ''}
    compatible = {'features': [ordered[3]]}
    with patch('filter_mate.adapters.public_api.project_control._json_answer',
               side_effect=[{'features': [catalogue_item]}, compatible]) as request:
        replacement = QGISFilterMateAccessor(None, None).search_imagery(**search_options)
    queries = [call.args for call in request.call_args_list]
    check('an explicit imagery fallback repeats the same bounded search and preserves the primary reference',
          replacement.platform == 'copernicus_dataspace' and replacement.count == 1
          and replacement.catalogue_only[0]['id'] == 'original-product'
          and replacement.datasets[0]['id'] == 'full-first'
          and replacement.fallback == {'platform': 'earth_search', 'reason': 'no_compatible_assets', 'catalogue_only': []}
          and len(queries) == 2 and queries[0][2] == queries[1][2]
          and replacement.requested_bbox == json.loads(queries[0][2])['bbox']
          and queries[1][1] == 'https://earth-search.aws.element84.com/v1/search')
    with patch('filter_mate.adapters.public_api.project_control._json_answer',
               side_effect=[{'features': [catalogue_item]}, {'error': 'catalogue unavailable'}]) as request:
        unavailable = QGISFilterMateAccessor(None, None).search_imagery(**search_options)
    check('an unavailable STAC fallback retains the requested bounds and reference from the primary catalogue',
          unavailable.count == 0 and unavailable.catalogue_only[0]['id'] == 'original-product'
          and unavailable.requested_bbox == search_options['bbox'] and unavailable.fallback['status'] == 'unavailable'
          and unavailable.fallback['primary_reason'] == 'no_compatible_assets' and 'reason' not in unavailable.fallback
          and request.call_args_list[0].args[2] == request.call_args_list[1].args[2])
    with patch('filter_mate.adapters.public_api.project_control._json_answer', return_value=compatible) as request:
        first = QGISFilterMateAccessor(None, None).search_imagery(**search_options)
    check('imagery keeps the primary source when compatible assets are available',
          first.count == 1 and first.fallback is None and request.call_count == 1)
    with patch('filter_mate.adapters.public_api.project_control._json_answer') as request:
        duplicate = refuses(lambda: search_imagery([4, 4, 8, 7], fallback_platform='earth_search'))
    check('imagery rejects a fallback to the same catalogue before querying it',
          'different primary and fallback' in duplicate and not request.called)
    alternate = dict(payload['features'][0], properties={'datetime': '2026-05-09T10:48:05Z',
                                                          'earthsearch:boa_offset_applied': False})
    with patch('filter_mate.adapters.public_api.project_control._json_answer',
               side_effect=[{'features': [catalogue_item]}, {'features': [alternate]}]):
        search_imagery(**search_options)
    area = 'SRID=2154;POLYGON((700000 6599990,700030 6599990,700030 6600000,700000 6600000,700000 6599990))'
    urls = [assets[key]['href'] for key in ('red', 'nir')]
    before_probe = set(project.mapLayers())
    with patch.object(imagery_availability, '_range_source', side_effect=[(red.source(), {}), (nir.source(), {})]), \
            patch('filter_mate.adapters.public_api.project_control._json_answer') as catalogue_query:
        inspected = QGISFilterMateAccessor(None, None).search_imagery(area=area, verify_assets=urls).datasets[0]
    check('STAC preflight reads aligned sample pixels and retains the original catalogue evidence without importing',
          inspected['availability']['status'] == 'pair_sample_readable'
          and inspected['availability']['common_valid_pixels'] == 2
          and inspected['availability']['grids_aligned']
          and {row['format']: row['availability']['valid_pixels'] for row in inspected['resources']} == {'red': 2, 'nir': 3}
          and inspected['imagery_fallback']['primary_platform'] == 'copernicus_dataspace'
          and source_metadata.candidate(urls[0])['metadata']['requested_bbox'] == [4, 4, 8, 7]
          and set(project.mapLayers()) == before_probe and not catalogue_query.called)
    shifted_probe = raster('Different probe grid', (8, 0, 8), 700005)
    with patch.object(imagery_availability, '_range_source', side_effect=[(red.source(), {}), (shifted_probe.source(), {})]):
        shifted = search_imagery(area=area, verify_assets=urls)['datasets'][0]['availability']
    project.removeMapLayer(shifted_probe.id())
    check('STAC preflight reports a pixel grid mismatch even when both assets can be sampled',
          shifted['status'] == 'grid_mismatch' and shifted['grids_aligned'] is False)
    masked_probe = raster('Disjoint valid sample', (-9999, -9999, 8))
    with patch.object(imagery_availability, '_range_source', side_effect=[(red.source(), {}), (masked_probe.source(), {})]):
        masked = search_imagery(area=area, verify_assets=urls)['datasets'][0]['availability']
    project.removeMapLayer(masked_probe.id())
    check('STAC preflight distinguishes two readable bands from a pair with common valid pixels',
          masked['status'] == 'no_common_valid_sample' and masked['common_valid_pixels'] == 0)
    from filter_mate.core.agent.open_data import RemoteFile

    with patch('filter_mate.adapters.public_api.project_control._probe', return_value=(urls[0], RemoteFile('red.tif', False, 8))):
        no_range = search_imagery(area=area, verify_assets=urls[:1])['datasets'][0]['availability']
    check('STAC preflight leaves a file without range support unverified', no_range['status'] == 'range_unavailable')
    for key, layer in (('red', red), ('nir', nir)):
        source_metadata.attach(layer, assets[key]['href'])
    check('loaded STAC bands preserve their collection identifier',
          all(source_metadata.sources_of(layer)[0]['collection_id'] == 'sentinel-2-l2a' for layer in (red, nir)))
    check('the loaded grid is independently compared with the catalogue request',
          all(source_metadata.stac_asset(layer)['grid_observation']['extent_relation'] == 'outside'
              and source_metadata.stac_asset(layer)['grid_observation']['pixel_size'] == [10, 10] for layer in (red, nir)))
    other_nir = raster('NIR of another scene', (8, 0, 8))
    other_url = f'{base}/other-nir.tif'
    other_asset = dict(assets['nir'], href=other_url)
    with patch('filter_mate.adapters.public_api.project_control._json_answer', return_value={
            'features': [dict(payload['features'][0], id='another-scene', assets={'nir': other_asset})]}):
        search_imagery([4, 4, 8, 7])
    with patch.object(imagery_availability, '_range_source') as remote:
        refused = refuses(search_imagery, area=area, verify_assets=[urls[0], other_url])
    check('STAC preflight refuses mixed scenes before asking either provider', 'same STAC scene' in refused and not remote.called)
    source_metadata.attach(other_nir, other_url)
    other_pair = {'RED': red.id(), 'NIR': other_nir.id()}
    before_invalid = set(project.mapLayers())
    check('NDVI refuses different known scenes at review and execution even with identical grids',
          'same STAC scene' in refuses(prepare, 'filtermate:ndvi', other_pair)
          and 'same STAC scene' in refuses(run_algorithm, 'filtermate:ndvi', other_pair)
          and set(project.mapLayers()) == before_invalid)
    check('a known near-infrared asset cannot fill the red input',
          'red reflectance band' in refuses(prepare, 'filtermate:ndvi', {'RED': nir.id(), 'NIR': red.id()}))
    plan = reviewed(prepare('filtermate:ndvi', {'RED': red.id(), 'NIR': nir.id()}))
    raster_note = 'The loaded raster bounds lie outside the requested area.'
    resolution_note = 'The loaded pixel size differs from the catalogue resolution.'
    check('the review identifies a catalogue resolution discrepancy for the affected band',
          resolution_note in plan['source_notes'][nir.id()] and resolution_note not in plan['source_notes'][red.id()])
    source_metadata.attach(red, assets['red']['href'])
    check('refreshing source evidence requires a new review even when the warnings are identical',
          'Review the proposal again' in refuses(reviewed, plan))
    plan = reviewed(prepare('filtermate:ndvi', plan['parameters']))
    editor = ProcessingProposalDialog(plan, [{'id': layer.id(), 'name': layer.name()} for layer in (red, nir)],
                                      revise)
    form = editor.forms[0]
    check('the review displays the acquired coverage caution for the selected rasters',
          raster_note in form._source_coverage.text())
    for combo in form.findChildren(QComboBox)[:2]:
        combo.setCurrentIndex(0)
    check('changing the selected inputs clears their old source notes', form._source_coverage.text() == '')
    editor.close()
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
    check('the NDVI records native pixel coverage from the output mask rather than the scene bounds',
          checks['ndvi_valid_pixels']['observed'] == {'method': 'exact', 'valid_pixels': 1,
                                                     'checked_pixels': 3, 'total_pixels': 3})
    check('the NDVI trace keeps a separate declaration for each acquired band',
          {row['format'] for row in trace['sources']} == {'red', 'nir'}
          and all(row['id'] == 'example-scene' and row['raster']['offset_applied'] is False
                  and row['metadata']['footprint_relation'] == 'partial'
                  and row['grid_observation']['extent_relation'] == 'outside' for row in trace['sources'])
          and not source_metadata.stac_asset(output))
    markdown = _markdown_report(report_payload(trace), '{}')
    check('the human-readable report carries observed bounds, the catalogue request and the access time',
          raster_note in markdown and resolution_note in markdown and 'Requested bounds (EPSG:4326) · 4, 4, 8, 7' in markdown
          and trace['sources'][0]['accessed'] in markdown)
    report_sources = report_payload(trace)['sources']
    fallback = {'primary_platform': 'copernicus_dataspace', 'reason': 'no_compatible_assets', 'references': [
        {'id': 'original-product', 'metadata': {'start': '2026-05-08T10:36:51Z', 'resolution_metres': 20}}]}
    check('the imagery report preserves the primary catalogue evidence alongside the acquired fallback bands',
          len(report_sources) == 2 and all(row.get('imagery_fallback') == fallback and row['platform'] == 'earth_search'
                                          and row['metadata']['start'] == '2026-05-09T10:48:05Z' for row in report_sources)
          and all(text in markdown for text in ('No compatible assets in the primary catalogue', 'original-product',
                  '2026-05-08T10:36:51Z', '2026-05-09T10:48:05Z', 'Declared resolution · 20 m'))
          and 'token=private' not in markdown)
    crop = run_algorithm('filtermate:ndvi', {'RED': red.id(), 'NIR': nir.id(),
                                            'EXTENT': '699990,700019,6599990,6600000 [EPSG:2154]'}, record_trace=True)
    cropped = project.mapLayer(crop['layers'][0]['layer_id'])
    check('the NDVI crop preserves the input pixel grid', cropped.width() == 2 and cropped.height() == 1
          and cropped.extent().xMaximum() == 700020)
    check('a snapped raster still reports the uncovered portion of the requested extent',
          any(item['rule'] == 'ndvi_requested_extent' and item['status'] == 'mismatch'
              and item['expected'][0] == 699990 and item['observed'][0] == 700000 for item in crop['output_discrepancies']))
    empty = run_algorithm('filtermate:ndvi', {'RED': red.id(), 'NIR': nir.id(),
                                            'EXTENT': '700020,700030,6599990,6600000 [EPSG:2154]'}, record_trace=True)
    check('a computed raster with no finite pixels reports a result discrepancy',
          any(item['rule'] == 'ndvi_valid_pixels' and item['observed']['valid_pixels'] == 0
              for item in empty['output_discrepancies']))
    shifted = raster('Shifted', (8, 8, 8), 700005)
    check('the NDVI proposal checks alignment and distinct bands before it runs',
          'align' in refuses(prepare, 'filtermate:ndvi', {'RED': red.id(), 'NIR': shifted.id()}).lower()
          and 'distinct' in refuses(prepare, 'filtermate:ndvi', {'RED': red.id(), 'NIR': red.id()}).lower())
    red_raw = raster('Red stored values', (2000, 1000, -9999))
    nir_raw = raster('NIR stored values', (4000, 2000, 4000))
    calibration = {'RED_SCALE': 0.0001, 'RED_OFFSET': -0.1, 'NIR_SCALE': 0.0002, 'NIR_OFFSET': -0.4}
    calibrated = prepare('filtermate:ndvi', {'RED': red_raw.id(), 'NIR': nir_raw.id(), **calibration})
    check('the NDVI proposal exposes explicit per-band calibration and rejects zero scale',
          all(calibrated['parameters'][key] == value for key, value in calibration.items())
          and 'positive' in refuses(prepare, 'filtermate:ndvi', dict(calibrated['parameters'], RED_SCALE=0)).lower())
    result = run_algorithm('filtermate:ndvi', calibrated['parameters'], record_trace=True)
    calibrated_layer = project.mapLayer(result['layers'][0]['layer_id'])
    observed_ndvi, ok = calibrated_layer.dataProvider().sample(QgsPointXY(700005, 6599995), 1)
    trace = for_layer(calibrated_layer)
    check('NDVI applies each scale and offset before division and records them while preserving NoData',
          ok and abs(observed_ndvi - 0.6) < 1e-6
          and all(trace['parameters'][key] == value for key, value in calibration.items())
          and raster_pixel_coverage(calibrated_layer)['valid_pixels'] == 1)
    path = str(work / 'large-ndvi.tif')
    dataset = gdal.GetDriverByName('GTiff').Create(path, 300, 300, 1, gdal.GDT_Float32)
    dataset.SetGeoTransform((700000, 10, 0, 6600000, 0, -10))
    dataset.SetProjection(crs.ExportToWkt())
    band = dataset.GetRasterBand(1)
    band.SetNoDataValue(-9999)
    band.Fill(0.7)
    band.WriteRaster(150, 150, 1, 1, struct.pack('f', -9999))
    band = dataset = None
    large = QgsRasterLayer(path, 'Large NDVI', 'gdal')
    check('a large raster is checked in bounded native-pixel windows with a reported denominator',
          raster_pixel_coverage(large) == {'method': 'sampled', 'valid_pixels': 2303,
                                          'checked_pixels': 2304, 'total_pixels': 90000})
    grid = raster('Masked bathymetry', (-24, -12, -9999))
    source_metadata.observe_gmrt_grid(grid, {'id': 'gmrt-topo-mask', 'grid_product': 'topo-mask',
                                            'platform': 'gmrt_bathymetry', 'format': 'geotiff'})
    observed = QGISFilterMateAccessor(None, None).describe_layer(grid.id()).source_records[0]
    check('a loaded numerical grid exposes signed values and pixel dimensions before it is used in Processing',
          observed['vertical_datum'] == 'unknown' and observed['value_unit'] == 'm'
          and observed['grid_observation']['pixel_size'] == [10, 10]
          and observed['grid_observation']['coverage']['value_range'] == [-24, -12]
          and observed['grid_observation']['coverage']['valid_pixels'] == 2)
    stale = source_metadata.stac_asset(other_nir)
    other_nir.setDataSource(nir.source(), other_nir.name(), 'gdal')
    check('changing a layer data source invalidates the previously identified STAC band',
          stale['id'] == 'another-scene' and other_nir.isValid() and not source_metadata.sources_of(other_nir))
    for layer in (red, nir, other_nir, output, cropped, shifted, red_raw, nir_raw, calibrated_layer, grid,
                  project.mapLayer(empty['layers'][0]['layer_id'])):
        project.removeMapLayer(layer.id())


def imagery_portability_check(*, native_save=False):
    from qgis.core import QgsCoordinateReferenceSystem
    from filter_mate.adapters.agent import data_store, processing_trace, source_metadata
    from filter_mate.adapters.agent.turn_effects import EffectsRecorder, apply_effects
    from filter_mate.adapters.public_api import project_control
    from filter_mate.adapters.public_api.processing_proposals import prepare
    from filter_mate.adapters.public_api.processing_tools import run_algorithm
    from filter_mate.core.agent.messages import ToolCallPart

    project = QgsProject.instance()
    files = {}
    scenes = {}
    inputs = {}
    projection = QgsCoordinateReferenceSystem('EPSG:2154').toWkt()
    for role, scene, band, value in (('RED', 'same-scene', 'red', 2), ('NIR', 'same-scene', 'nir', 8),
                                     ('OTHER', 'another-scene', 'nir', 8)):
        file = work / f'fixture-{role.lower()}.tif'
        dataset = gdal.GetDriverByName('GTiff').Create(str(file), 2, 1, 1, gdal.GDT_Float32)
        dataset.SetGeoTransform((700000, 10, 0, 6600000, 0, -10))
        dataset.SetProjection(projection)
        dataset.GetRasterBand(1).Fill(value)
        dataset = None
        url = f'https://files.example.org/{scene}/{band}.tif'
        files[url] = file.read_bytes()
        item = scenes.setdefault(scene, {'id': scene, 'collection': 'sentinel-2-l2a', 'assets': {},
                                         'bbox': [2.9, 46.4, 3.1, 46.6]})
        item['assets'][band] = {'href': url, 'type': 'image/tiff'}
        inputs[role] = url

    def fetch(url, **options):
        if not options.get('headers_only'):
            options['sink'](files[url])
        return SimpleNamespace(status=200, headers={'content-type': 'image/tiff'})

    with patch.object(project_control, '_json_answer', return_value={'features': list(scenes.values())}):
        assert project_control.search_imagery([2.99, 46.49, 3.01, 46.51])['count'] == 2
    effects = EffectsRecorder()
    with patch.object(project_control, 'fetch', side_effect=fetch), \
            patch.object(project_control, 'resolved_problem', return_value=''):
        for role, url in inputs.items():
            effects.before_call(ToolCallPart(role, 'add_layer', {}))
            inputs[role] = project_control.add_layer(url, name=role, kind='raster')['layer_id']
            effects.after_call()
    acquisition = effects.finish()
    parameters = {key: inputs[key] for key in ('RED', 'NIR')}
    original = {role: project.mapLayer(layer_id).source() for role, layer_id in inputs.items()}
    records = {role: source_metadata.stac_asset(project.mapLayer(layer_id)) for role, layer_id in inputs.items()}
    check('the actual add_layer path identifies the downloaded red and near-infrared STAC assets',
          records['RED']['format'] == 'red' and records['NIR']['format'] == 'nir'
          and all(record['file_access'] == 'download' for record in records.values())
          and all(data_store.managed_path(source) for source in original.values()))

    suffix = 'native' if native_save else 'agent'
    folder = work / f'stac-{suffix}'
    folder.mkdir()
    filename = folder / 'imagery.qgz'
    with patch.object(project, 'write', return_value=False):
        check('a failed save rolls back both the data source and the STAC binding',
              'could not be saved' in refuses(data_store.persist, project, str(filename))
              and not list(folder.iterdir())
              and all(project.mapLayer(layer_id).source() == original[role]
                      and source_metadata.stac_asset(project.mapLayer(layer_id)) == records[role]
                      for role, layer_id in inputs.items()))
    if native_save:
        from qgis.PyQt.QtWidgets import QMessageBox
        from filter_mate.ui.controllers.agent_data import AgentDataController

        panel = QMainWindow()
        controller = AgentDataController(SimpleNamespace(panel=panel, chat_busy=lambda: False))
        with patch.object(controller, '_ask_to_save', return_value=QMessageBox.StandardButton.Yes):
            check('native QGIS Save writes the downloaded bands as project data', project.write(str(filename)))
        controller.close()
        panel.close()
    else:
        data_store.persist(project, str(filename))
    check('making a STAC download durable retains its original acquisition record',
          all(Path(project.mapLayer(layer_id).source()).parent == folder
              and source_metadata.stac_asset(project.mapLayer(layer_id)) == records[role]
              for role, layer_id in inputs.items()))
    apply_effects(acquisition, undo=True)
    apply_effects(acquisition, undo=False)
    check('undo and redo after saving restore STAC assets on the durable files',
          all(Path(project.mapLayer(layer_id).source()).parent == folder
              and source_metadata.stac_asset(project.mapLayer(layer_id)) == records[role]
              for role, layer_id in inputs.items()))

    project.clear()
    moved = folder.rename(work / f'stac-moved-{suffix}')
    check('the relocated project identifies its saved STAC bands without a catalogue session',
          project.read(str(moved / filename.name))
          and all(Path(project.mapLayer(layer_id).source()).parent == moved
                  and source_metadata.stac_asset(project.mapLayer(layer_id)) == records[role]
                  for role, layer_id in inputs.items()))
    check('the reopened NDVI proposal still refuses an aligned near-infrared band from another scene',
          'same STAC scene' in refuses(prepare, 'filtermate:ndvi', dict(parameters, NIR=inputs['OTHER'])))
    result = run_algorithm('filtermate:ndvi', parameters, record_trace=True)
    output = project.mapLayer(result['layers'][0]['layer_id'])
    trace = processing_trace.report_payload(processing_trace.for_layer(output))
    value, ok = output.dataProvider().sample(QgsPointXY(700005, 6599995), 1)
    check('NDVI on the moved project reproduces the reference value and both distinct band citations',
          ok and abs(value - 0.6) < 1e-6
          and {row['format']: row for row in trace['sources']} == {key.lower(): records[key] for key in parameters})
    replaced = project.mapLayer(inputs['OTHER'])
    path = work / Path(replaced.source()).name
    shutil.copyfile(replaced.source(), path)
    replaced.setDataSource(str(path), replaced.name(), 'gdal')
    check('a file with the same basename elsewhere cannot inherit the original STAC identity',
          replaced.isValid() and not source_metadata.stac_asset(replaced) and not source_metadata.sources_of(replaced))
    project.clear()


def zonal_statistics_check():
    import json
    import struct

    from qgis.core import QgsCoordinateReferenceSystem
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtWidgets import QCheckBox, QListWidget
    from filter_mate.adapters.agent import processing_checks, processing_trace
    from filter_mate.adapters.agent.data_store import store_for
    from filter_mate.adapters.public_api import processing_tools
    from filter_mate.adapters.public_api.processing_model_from_runs import from_runs
    from filter_mate.adapters.public_api.processing_proposals import prepare, revise
    from filter_mate.core.agent.messages import ToolResultPart
    from filter_mate.core.agent.processing_policy import ZONAL_STATISTICS
    from filter_mate.core.agent.tool_executor import ToolFailure
    from filter_mate.filtermate_api.accessors.qgis import QGISFilterMateAccessor
    from filter_mate.filtermate_api.agent_tools import build_handlers
    from filter_mate.ui.controllers.agent_chat_controller import _with_recorded_run
    from filter_mate.ui.controllers.agent_processing import (
        _markdown_report, _replay_plan, _trace_text, history_tool, show_history)
    from filter_mate.ui.widgets.agent_processing import ProcessingProposalDialog

    project = QgsProject.instance()
    before = set(project.mapLayers())
    raster_path = work / 'zonal-dem.tif'
    dataset = gdal.GetDriverByName('GTiff').Create(str(raster_path), 3, 1, 1, gdal.GDT_Float32)
    dataset.SetGeoTransform((700000, 10, 0, 6600010, 0, -10))
    dataset.SetProjection(QgsCoordinateReferenceSystem('EPSG:2154').toWkt())
    band = dataset.GetRasterBand(1)
    band.SetNoDataValue(-9999)
    band.WriteRaster(0, 0, 3, 1, struct.pack('fff', 0, 100, -9999))
    band = dataset = None
    elevation = QgsRasterLayer(str(raster_path), 'Elevation grid', 'gdal')
    zones = QgsVectorLayer('Polygon?crs=EPSG:2154&field=code:string', 'Elevation zones', 'memory')
    for label, minimum, maximum in [('zero', 700000, 700010), ('mean', 700000, 700020),
                                    ('nodata', 700020, 700030), ('outside', 700030, 700040)]:
        feature = QgsFeature(zones.fields())
        feature.setAttributes([label])
        feature.setGeometry(QgsGeometry.fromWkt(f'POLYGON(({minimum} 6600000, {maximum} 6600000, '
                                               f'{maximum} 6600010, {minimum} 6600010, {minimum} 6600000))'))
        zones.dataProvider().addFeatures([feature])
    zones.updateExtents()
    project.addMapLayers([zones, elevation])
    parameters = {'INPUT': zones.id(), 'INPUT_RASTER': elevation.id(), 'RASTER_BAND': 1, 'COLUMN_PREFIX': 'alt_'}
    option = next(row for row in processing_tools.describe_algorithm(ZONAL_STATISTICS)['parameters']
                  if row['name'] == 'STATISTICS')
    mean, median = option['options'][2:4]
    check('the algorithm description maps the exact statistics labels to their zero-based indices',
          option['multiple'] and option['options_by_index']['2'] == mean
          and option['options_by_index']['3'] == median and 'zero-based' in option['value'])
    labelled = prepare(ZONAL_STATISTICS, dict(parameters, STATISTICS=[mean, option['options'][0]]))
    layers = [{'id': layer.id(), 'name': layer.name()} for layer in (zones, elevation)]
    editor = ProcessingProposalDialog(labelled, layers, revise)
    choices = editor.findChild(QListWidget, 'STATISTICS')
    current = editor.forms[0].arguments()[0]
    check('zonal review displays the selected labels and keeps the supplied enum order',
          choices.item(2).text() == mean and choices.item(2).checkState() == Qt.CheckState.Checked
          and choices.item(3).text() == median and choices.item(3).checkState() == Qt.CheckState.Unchecked
          and current['STATISTICS'] == [2, 0])
    choices.item(0).setCheckState(Qt.CheckState.Unchecked)
    choices.item(3).setCheckState(Qt.CheckState.Checked)
    editor._validate()
    check('editing the checked statistics reaches the validated Processing proposal',
          editor.revised is not None and editor.revised['parameters']['STATISTICS'] == [2, 3])
    default = choices.parent().findChild(QCheckBox)
    default.setChecked(True)
    check('choosing the algorithm default omits the explicit statistics',
          choices.isHidden() and 'STATISTICS' not in editor.forms[0].arguments()[0])
    read_only = ProcessingProposalDialog(labelled, layers, revise, read_only=True)
    check('in Respond mode the statistics remain readable and disabled',
          not read_only.findChild(QListWidget, 'STATISTICS').isEnabled())
    editor.deleteLater()
    read_only.deleteLater()

    automatic = dict(parameters, STATISTICS=[2], OUTPUT='')
    proposal = prepare(ZONAL_STATISTICS, automatic)
    canonical = prepare(ZONAL_STATISTICS, dict(automatic, OUTPUT=None))
    check('an empty managed destination has the same review and signature as the default',
          proposal['parameters']['OUTPUT'] is None and proposal['signature'] == canonical['signature']
          and [row['name'] for row in proposal['outputs']] == ['OUTPUT'])
    before_invalid = set(project.mapLayers())
    for invalid, message in ((False, 'cannot be skipped'), ('terrain.gpkg', 'managed storage'),
                             ('../mean_elevation', 'names.OUTPUT')):
        request = dict(automatic, OUTPUT=invalid)
        review_error = refuses(prepare, ZONAL_STATISTICS, request)
        execution_error = refuses(processing_tools.run_algorithm, ZONAL_STATISTICS, request)
        check(f'zonal review and execution reject {invalid!r} as a required destination',
              message in review_error and review_error == execution_error and set(project.mapLayers()) == before_invalid)
    title = 'Altitude moyenne'
    labelled_output = dict(automatic, OUTPUT=title)
    named_review = prepare(ZONAL_STATISTICS, labelled_output)
    named_run = processing_tools.run_algorithm(ZONAL_STATISTICS, labelled_output, record_trace=True)
    named_layer = project.mapLayer(named_run['layers'][0]['layer_id'])
    named_trace = processing_trace.for_layer(named_layer)
    output_path = Path(named_layer.source().partition('|')[0])
    check('a plain destination label names the layer while QGIS writes to managed storage',
          named_review['parameters']['OUTPUT'] is True and named_review['names'] == {'OUTPUT': title}
          and named_layer.name() == title and named_trace['names'] == {'OUTPUT': title}
          and named_trace['parameters']['OUTPUT'] is True
          and output_path.is_file() and output_path.is_relative_to(store_for().root))
    project.removeMapLayer(named_layer.id())
    guessed = {'zone_layer': zones.id(), 'input': elevation.id(), 'aggregate': 'mean'}
    review_error = refuses(prepare, ZONAL_STATISTICS, guessed)
    execution_error = refuses(processing_tools.run_algorithm, ZONAL_STATISTICS, guessed)
    check('incorrect zonal parameter names return the exact spelling before any layer lookup',
          'unknown parameter(s) aggregate, input, zone_layer' in review_error
          and all(key in review_error for key in ('INPUT', 'INPUT_RASTER', 'RASTER_BAND', 'STATISTICS'))
          and review_error == execution_error and set(project.mapLayers()) == before_invalid)

    for choice, expected_value, statistics in (([2], [2], [2]), ([2, 0], [2, 0], [2, 0]), (mean, 2, [2])):
        chosen = dict(parameters, STATISTICS=choice)
        reviewed = prepare(ZONAL_STATISTICS, chosen)
        check('zonal review binds a numeric elevation grid and retains the chosen statistics',
              reviewed['parameters']['INPUT_RASTER'] == elevation.id()
              and reviewed['parameters']['STATISTICS'] == expected_value)
        answer = processing_tools.run_algorithm(ZONAL_STATISTICS, chosen, record_trace=True)
        result = project.mapLayer(answer['layers'][0]['layer_id'])
        means = {feature['code']: feature['alt_mean'] for feature in result.getFeatures()}
        check('zonal means distinguish a valid zero from NoData and from a zone outside the raster',
              means['zero'] == 0 and means['mean'] == 50
              and not any(isinstance(means[key], (int, float)) for key in ('nodata', 'outside')))
        check('zonal output contains the mean and only includes a count when requested',
              {name for name in result.fields().names() if name.startswith('alt_')}
              == ({'alt_mean', 'alt_count'} if 0 in statistics else {'alt_mean'}))
        record = processing_trace.for_layer(result)
        journal = processing_trace.report_payload(record)
        coverage = next(row for row in journal['checks'] if row['rule'] == 'zonal_raster_coverage')
        markdown = _markdown_report(journal, json.dumps(journal))
        check('the zonal report shows both zones without results and keeps the valid zero',
              coverage['observed'] == {'zones_checked': 4, 'zones_without_values': 2, 'complete': True,
                                       'mean_field': 'alt_mean'}
              and coverage['status'] == 'mismatch' and '2 of 4 checked zones have no raster result' in markdown
              and coverage in answer['output_discrepancies']
              and answer['layers'][0]['zonal_coverage'] == dict(coverage['observed'], status='mismatch'))
        summary = history_tool({})
        details = history_tool({'layer': result.id()})
        choices = {"STATISTICS": [{"index": index, "label": option['options'][index]} for index in statistics]}
        check('an execution records the actual option labels for the tool, reports and editable replay',
              choices == answer['enum_selections'] == journal['enum_selections'] == details['enum_selections']
              and f"STATISTICS = {mean} (2)" in _trace_text(record)
              and f"STATISTICS · {mean} (2)" in markdown
              and _replay_plan(record)['parameters']['STATISTICS'] == statistics)
        if statistics == [2]:
            model = from_runs([record], record['run_id'], 'recorded_zonal_mean')
            check('a reusable model preserves the recorded statistics',
                  model['steps'][0]['parameters']['STATISTICS'] == statistics)
        check('Processing history directs the model to the original run for the checked counts',
              summary['runs'][0]['run_id'] == answer['trace_id'] and 'checks' not in summary['runs'][0]
              and 'output layer or run_id' in summary['detail_note']
              and coverage in details['checks'] and 'including discrepancies' in details['report_export'])

    handlers = build_handlers(QGISFilterMateAccessor(None, None), work)
    describe = _with_recorded_run(handlers['describe_layer'])
    statistics = _with_recorded_run(handlers['layer_statistics'])
    args = {'layer': result.id(), 'field': 'alt_mean', 'group_by': '', 'measure': '', 'selected_only': False, 'limit': 20}
    reference = describe({'layer': result.id()})['processing_run']
    check('layer description and current statistics both point to the recorded zonal run',
          reference == statistics(args)['processing_run'] and reference['run_id'] == record['run_id']
          and reference['algorithm_id'] == ZONAL_STATISTICS and 'processing_history' in reference['details']
          and 'processing_run' not in describe({'layer': zones.id()}))
    exact_history = history_tool({'run_id': reference['run_id']})
    check('the exact recorded run is found with its checks when the ID is supplied as the layer',
          history_tool({'layer': reference['run_id']}) == exact_history and coverage in exact_history['checks'])
    homonym = QgsVectorLayer('Point?crs=EPSG:4326', reference['run_id'], 'memory')
    project.addMapLayer(homonym)
    try:
        check('a known layer without a run takes precedence over a same-named run ID',
              history_tool({'layer': reference['run_id']}) == {
                  'status': 'no_recorded_run', 'layer_id': homonym.id(), 'layer_name': homonym.name()}
              and history_tool({'run_id': reference['run_id']}) == exact_history)
    finally:
        project.removeMapLayer(homonym.id())
    links, notes, transcript = [], [], []
    chat = SimpleNamespace(panel=SimpleNamespace(add_link=lambda title, action: links.append((title, action)),
                                                add_note=notes.append),
                           _memory_generation=1, _record=lambda *entry: transcript.append(entry))
    show_history(chat, ToolResultPart('record', json.dumps(exact_history)))
    with patch('filter_mate.ui.controllers.agent_processing.open_trace') as open_trace:
        title, action = links[0]
        action()
        check('reading a historical discrepancy offers details and export for the exact recorded run',
              title == 'Processing details' and 'Discrepancy' in notes[0]
              and [label for label, _ in links] == ['Processing details', 'Export report…']
              and '2 of 4 checked zones have no raster result' in notes[0]
              and transcript == [('note', notes[0])]
              and open_trace.call_args.args[1] == reference['run_id'])

    zones.selectByIds([feature.id() for feature in zones.getFeatures() if feature['code'] in ('zero', 'mean')])
    selected = {'layer': zones.id(), 'selected_only': True}
    answer = processing_tools.run_algorithm(ZONAL_STATISTICS, dict(parameters, INPUT=selected, OUTPUT=''), record_trace=True)
    result = project.mapLayer(answer['layers'][0]['layer_id'])
    journal = processing_trace.for_layer(result)
    coverage = next(row for row in journal['checks'] if row['rule'] == 'zonal_raster_coverage')
    check('an empty destination writes one managed layer and records the default for replay',
          len(answer['layers']) == 1 and answer['layers'][0]['output'] == 'OUTPUT'
          and journal['parameters']['OUTPUT'] is None and _replay_plan(journal)['parameters']['OUTPUT'] is None)
    check('the default zonal statistics report verifies only the selected zones actually processed',
          coverage['status'] == 'passed' and coverage['observed']['zones_checked'] == 2
          and coverage['observed']['zones_without_values'] == 0 and 'output_discrepancies' not in answer
          and answer['layers'][0]['zonal_coverage'] == dict(coverage['observed'], status='passed'))
    with patch.object(processing_checks, 'MAX_ZONAL_FEATURES', 1):
        check('zonal inspection is explicitly partial when it reaches its limit',
              processing_checks.zonal_result_coverage(result, [0, 1, 2]) == {
                  'zones_checked': 1, 'zones_without_values': 0, 'complete': False, 'mean_field': 'alt_mean'})
    check('a sum by itself does not establish zonal coverage', processing_checks.zonal_result_coverage(result, [1]) is None)

    rendered = QgsRasterLayer('type=xyz&url=https://example.org/{z}/{x}/{y}.png', 'Rendered relief', 'wms')
    check('the offline XYZ fixture uses the rendered-map provider', rendered.isValid() and rendered.providerType() == 'wms')
    from filter_mate.filtermate_core.domain.stream_copy import KIND_IMAGE, PROPERTY, LocalCopy
    copied_map = QgsRasterLayer(str(raster_path), 'Local copy of rendered relief', 'gdal')
    copied_map.setCustomProperty(PROPERTY, LocalCopy(
        KIND_IMAGE, rendered.source(), rendered.providerType(), copied_map.source(),
        (700000, 6600000, 700030, 6600010), 'EPSG:2154', '2026-12-13').to_json())
    project.addMapLayers([rendered, copied_map], False)
    check('read-only layer inspection leaves the numeric DEM usable',
          'zonal_statistics_limit' not in describe({'layer': elevation.id()}))
    before_refusal = set(project.mapLayers())
    for map_layer in (rendered, copied_map):
        limit = describe({'layer': map_layer.id()})['zonal_statistics_limit']
        wrong = dict(parameters, INPUT_RASTER=map_layer.id(), STATISTICS=[2])
        with patch.object(processing_tools, '_run', side_effect=AssertionError('a rendered map reached Processing')) as run:
            review_error = refuses(prepare, ZONAL_STATISTICS, wrong)
            run_error = refuses(processing_tools.run_algorithm, ZONAL_STATISTICS, wrong, record_trace=True)
        check(f'zonal inspection, review and execution explain why {map_layer.name()} needs a DEM',
              'numeric raster such as a DEM' in limit and limit in review_error and review_error == run_error
              and not run.called and set(project.mapLayers()) == before_refusal)
    project.removeMapLayers(list(set(project.mapLayers()) - before))


def service_area_check():
    import json

    from qgis import utils as qgis_utils
    from qgis.PyQt.QtCore import QTranslator
    from qgis.PyQt.QtWidgets import QToolBox
    from filter_mate.adapters.agent import processing_trace, reference_store, source_metadata, source_search
    from filter_mate.adapters.public_api.filter_mate_public_api import FilterMatePublicAPI
    from filter_mate.adapters.public_api.processing_proposals import prepare, reviewed, service_area
    from filter_mate.adapters.public_api.processing_tools import run_algorithm
    from filter_mate.ui.widgets.agent_processing import ProcessingCatalogueDialog, ProcessingProposalDialog
    from filter_mate.adapters.public_api.processing_catalogue import catalogue
    from filter_mate.adapters.public_api.processing_proposals import revise
    from filter_mate.adapters.public_api.wfs_catalog import parse_capabilities
    from filter_mate.core.agent.messages import ToolCallPart
    from filter_mate.core.agent.tool_catalog import chat_tools
    from filter_mate.core.agent.tool_executor import ToolExecutor, ToolFailure
    from filter_mate.ui.controllers import agent_library
    from filter_mate.ui.controllers.agent_chat_controller import AgentChatController
    from filter_mate.ui.controllers.agent_processing import catalogue_tool, diagnose, propose

    project = QgsProject.instance()
    network = QgsVectorLayer('LineString?crs=EPSG:2154&field=connected:integer', 'Pedestrian routes', 'memory')
    local_catalogue = catalogue_tool({'query': 'filtermate missing test algorithm', 'geometry': 'polygon'})
    local_plugin = diagnose({'plugin_id': 'filtermate-test-plugin'})
    searchable_plugin = diagnose({'plugin_id': 'filtermate-test-plugin'}, search_offered=True)
    check('empty capability results explicitly describe the searched QGIS registry',
          local_catalogue['scope'] == 'registered Processing algorithms in this QGIS session'
          and local_catalogue['total'] == 0 and 'matches these filters' in local_catalogue['summary']
          and 'matches_with_other_outputs' not in local_catalogue)
    polygon = catalogue_tool({'query': 'native:serviceareafrompoint', 'geometry': 'polygon', 'provider': 'native'})
    check('geometry checking keeps the exact matches separate from other declared outputs in the same registry',
          polygon['total'] == 0 and polygon['algorithms'] == [] and polygon['requested_output_geometry'] == 'polygon'
          and polygon['matches_with_other_outputs'][0]['id'] == 'native:serviceareafrompoint'
          and polygon['matches_with_other_outputs'][0]['geometries'] == ['line', 'point'])
    check('the auxiliary geometry check still limits results to the requested provider',
          'matches_with_other_outputs' not in catalogue_tool({
              'query': 'native:serviceareafrompoint', 'geometry': 'polygon', 'provider': 'missing-provider'}))
    check('local plugin diagnosis points to the official repository tool only when offered',
          local_plugin['scope'] == 'local QGIS session' and not local_plugin['plugin']['loaded']
          and 'official_plugin_search' not in local_plugin
          and searchable_plugin['official_plugin_search']['tool'] == 'search_processing_extensions'
          and searchable_plugin['official_plugin_search']['source'] == 'qgis_plugins')
    plugin_index = (b'<plugins><pyqgis_plugin name="Sample Routing" version="1.0">'
                    b'<description>Isochrone polygons</description>'
                    b'<author_name>Sample maintainer</author_name>'
                    b'<download_url>https://plugins.qgis.org/plugins/sampleRouting/version/1.0/download/</download_url>'
                    b'</pyqgis_plugin></plugins>')
    for encoding in ('utf-8', 'utf-16'):
        content = '<!DOCTYPE plugins><plugins/>'.encode(encoding)
        with patch.object(source_search, '_catalogue_reply', return_value=content):
            check(f'the official plugin catalogue rejects a document type encoded as {encoding}',
                  'unexpected document type' in refuses(source_search.search_processing_extensions, 'isochrone', 5,
                                                        'qgis_plugins'))
    with patch.object(source_search, '_catalogue_reply', return_value=plugin_index) as catalogue_request, \
            patch.object(qgis_utils, 'available_plugins', []), patch.object(qgis_utils, 'active_plugins', ['sampleRouting']):
        found = source_search.search_processing_extensions('isochrone', 5, 'qgis_plugins')
    candidate, = found['results']
    check('the official plugin result combines its canonical citation with the real local registry observation',
          candidate['citation'] == '[sampleRouting](https://plugins.qgis.org/plugins/sampleRouting/)'
          and candidate['local_plugin'] == {'listed': True, 'loaded': True} and candidate['verified'] is False
          and catalogue_request.call_count == 1 and '/plugins/plugins.xml?qgis=' in catalogue_request.call_args.args[0])
    pinned_before = reference_store.read(project)
    actions = []
    dialog = SimpleNamespace(_memory_generation=1, panel=SimpleNamespace(add_link=lambda label, click: actions.append(click)))
    impostor = dict(candidate, url='https://example.net/plugins/sampleRouting/')
    agent_library.offer_search_references(dialog, json.dumps(dict(found, results=[impostor])), qgis_plugins=True)
    check('an unofficial plugin page cannot be pinned from the official catalogue result', not actions)
    agent_library.offer_search_references(dialog, json.dumps(found), qgis_plugins=True)
    check('offering the plugin citation leaves the bibliography unchanged until the user chooses it',
          len(actions) == 1 and reference_store.read(project) == pinned_before)
    with patch.object(agent_library, 'choose_reference', side_effect=lambda _parent, rows, _title: rows[0]) as choose:
        actions[-1]()
        dialog._memory_generation += 1
        actions[-1]()
    saved = reference_store.read(project)
    check('pinning an official plugin keeps its publisher, version and public URL as a software reference',
          choose.call_count == 1 and saved == [*pinned_before, {
              'title': 'Sample Routing', 'url': 'https://plugins.qgis.org/plugins/sampleRouting/', 'kind': 'software',
              'author': 'Sample maintainer', 'version': '1.0'}])
    reference_store._write(project, pinned_before)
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
    capabilities = b'''<WFS_Capabilities><FeatureTypeList><FeatureType><Name>roads</Name>
      <WGS84BoundingBox><LowerCorner>-1 45</LowerCorner><UpperCorner>3 48</UpperCorner></WGS84BoundingBox>
      </FeatureType></FeatureTypeList></WFS_Capabilities>'''
    records, _ = parse_capabilities(capabilities)
    check('WFS capabilities give the named product bounds in longitude and latitude', records[0]['bbox'] == [-1, 45, 3, 48])
    edition = {'id': 'routes-2025', 'title': 'Pedestrian routes', 'publisher': 'Example city',
               'page': 'https://data.example.org/datasets/routes?session=hidden',
               'metadata': {'licence': 'CC-BY-4.0', 'start': '2025-01-01', 'bbox': records[0]['bbox']},
               'resources': [{'url': network_url, 'format': 'gpkg'}]}
    source_metadata.remember('example', 'https://data.example.org', 'ckan', [edition])
    source_metadata.attach(network, network_url, requested_bbox=[2, 46, 4, 47])
    origin = {'x': 700000, 'y': 6600000, 'crs': 'EPSG:2154'}
    plan = service_area(network.id(), origin, 10, 4.5, 25)
    check('service area proposal records the real network, cost in hours and line output',
          plan['parameters']['INPUT'] == network.id() and any(
              abs(plan['parameters'][key] - 1 / 6) < 1e-10 for key in plan['units'] if plan['units'][key] == 'h')
          and [output['geometry'] for output in plan['outputs']] == ['line'])
    generic_parameters = dict(plan['parameters'], START_POINT=origin)
    generic = prepare(plan['algorithm_id'], generic_parameters)
    check('a generic Processing proposal resolves an explicit point object to the same point as the service-area form',
          generic['parameters']['START_POINT'] == plan['parameters']['START_POINT'])
    check('a point object requires a usable CRS and finite coordinates',
          'CRS' in refuses(prepare, plan['algorithm_id'], dict(generic_parameters, START_POINT=dict(origin, crs='EPSG:0')))
          and 'finite' in refuses(prepare, plan['algorithm_id'], dict(generic_parameters, START_POINT=dict(origin, x=True))))
    host = QToolBox()
    api = FilterMatePublicAPI(None)
    chat = AgentChatController(lambda page: host.addItem(page, 'AGENT'), SimpleNamespace(get_public_api=lambda: api), host)
    chat._posture = 'propose'
    try:
        before = set(project.mapLayers())
        before_layouts = set(project.layoutManager().layouts())
        arguments = {'network': network.id(), 'origin': origin, 'minutes': 10, 'speed_kmh': 4.5, 'snap_metres': 25}
        answer = propose(chat, {'algorithm_id': plan['algorithm_id'], 'parameters': arguments})
        check('service-area arguments in a generic proposal open the same QGIS review without generating layers',
              answer['proposed'] and answer['units'] == plan['units'] and answer['outputs'] == plan['outputs']
              and set(project.mapLayers()) == before)
        nested = {'service_area': dict(arguments, network=network.name()), 'input_layer': network.id()}
        answer = propose(chat, {'parameters': nested, 'layout_name': 'Pedestrian access'})
        check('nested service-area name and ID open a review with the layout and preserve the project before approval',
              answer['proposed'] and answer['outputs'] == plan['outputs'] and answer['layout_name'] == 'Pedestrian access'
              and set(project.mapLayers()) == before and set(project.layoutManager().layouts()) == before_layouts)
        repeated = {'network': network.name(), 'origin_x': origin['x'], 'origin_y': origin['y'],
                    'minutes': 10, 'speed_kmh': 4.5, 'snap_tolerance_metres': 25}
        proposal = {'algorithm_id': plan['algorithm_id'], 'parameters': repeated, 'service_area': arguments}
        tool = next(spec for spec in chat_tools() if spec.name == 'propose_processing')
        executor = ToolExecutor((tool,), {tool.name: lambda args: propose(chat, args)})
        result = executor.execute(ToolCallPart('reachable-lines', tool.name, dict(proposal, steps=[])))
        answer = json.loads(result.content) if not result.is_error else {}
        check('a service area with an empty step list prepares the same reviewed output through the tool',
              answer.get('proposed') and answer['units'] == plan['units'] and answer['outputs'] == plan['outputs']
              and set(project.mapLayers()) == before and set(project.layoutManager().layouts()) == before_layouts)
        reach_tool = next(spec for spec in chat_tools() if spec.name == 'propose_service_area')
        reach_executor = ToolExecutor((reach_tool,), {reach_tool.name: chat._propose_service_area_tool})
        prepared = reach_executor.execute(ToolCallPart('service-area-review', reach_tool.name, arguments))
        invalid = reach_executor.execute(ToolCallPart('extra-map', reach_tool.name, dict(arguments, layout_name='Map')))
        extra_points = reach_executor.execute(ToolCallPart('extra-points', reach_tool.name, dict(arguments, boundary=True)))
        prepared_answer = json.loads(prepared.content) if not prepared.is_error else {}
        check('the dedicated service-area tool opens a review for lines and rejects additional outputs',
              prepared_answer.get('proposed') and prepared_answer['outputs'] == plan['outputs']
              and prepared_answer['optimized_for'] == 'travel_time'
              and 'layout_name' not in prepared_answer and invalid.is_error and 'layout_name' in invalid.content
              and extra_points.is_error and 'boundary' in extra_points.content
              and set(project.mapLayers()) == before and set(project.layoutManager().layouts()) == before_layouts)
        chat._last_request = 'Prépare les tronçons accessibles depuis 7e5,6.6e6 [EPSG:2154].'
        exact_point = dict(arguments, origin='request_point')
        reference = reach_executor.execute(ToolCallPart('map-point-review', reach_tool.name, exact_point))
        check('the service-area review uses the clicked coordinates and CRS from the current request',
              not reference.is_error and json.loads(reference.content)['origin'] == origin
              and set(project.mapLayers()) == before)
        chat._last_request = 'Prépare les tronçons sur ce réseau.'
        absent = reach_executor.execute(ToolCallPart('missing-map-point', reach_tool.name, exact_point))
        check('a later request cannot reuse this point unless it supplies it again',
              absent.is_error and 'current request' in absent.content and set(project.mapLayers()) == before)
        problem = ''
        try:
            propose(chat, dict(proposal, parameters=dict(repeated, origin_y=660000)))
        except ToolFailure as failure:
            problem = str(failure)
        check('QGIS rejects a conflicting easting or northing before creating any layer or layout',
              'origin.y' in problem and set(project.mapLayers()) == before
              and set(project.layoutManager().layouts()) == before_layouts)
    finally:
        chat.shutdown()
        host.close()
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
    original = source_metadata.sources_of(network)
    source_metadata.keep(network, [dict(original[0], service='wfs', vector_observation={
        'mode': 'copy', 'copy_complete': True, 'server_count': 4, 'copied_count': 3,
    })])
    wfs_plan = service_area(network.id(), origin, 10, 4.5, 25)
    layer_options = [{'id': network.id(), 'name': network.name()}]
    english = ProcessingProposalDialog(wfs_plan, layer_options, revise)
    check('the English Processing review shows the WFS copy count mismatch',
          'The copy count differs from the service count for that request.' in english.forms[0]._source_coverage.text())
    english.close()
    translator = QTranslator()
    assert translator.load(str(Path(package.__path__[0]) / 'i18n' / 'FilterMate_fr.qm'))
    app.installTranslator(translator)
    try:
        french = ProcessingProposalDialog(wfs_plan, layer_options, revise)
        check('the French Processing review shows the same WFS copy count mismatch',
              'Le nombre d’entités copiées diffère du nombre annoncé' in french.forms[0]._source_coverage.text())
        french.close()
    finally:
        app.removeTranslator(translator)
        source_metadata.keep(network, original)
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
    check('a start beyond the snap tolerance is refused before review',
          'tolerance' in refuses(service_area, network.id(), distant, 10, 4.5, 25))
    if 'POINT_TOLERANCE' in plan['parameters']:
        error = refuses(run_algorithm, plan['algorithm_id'], dict(plan['parameters'], START_POINT=distant),
                        record_trace=True)
        check('a direct Processing run also rejects a start beyond the snap tolerance',
              'failed' in error.lower() or 'tolerance' in error.lower())
        network.selectByIds(feature_ids[2:])
        picked = dict(plan['parameters'], INPUT={'layer': network.id(), 'selected_only': True})
        check('the snap-tolerance check uses the selected lines when the review requests them',
              'tolerance' in refuses(prepare, plan['algorithm_id'], picked))
        network.removeSelection()
    trace = processing_trace.for_layer(reach)
    check('the output links to its completed run with arguments, inputs and runtime versions',
          trace['status'] == 'succeeded' and trace['parameters']['INPUT'] == network.id()
          and trace['qgis_version'] == Qgis.QGIS_VERSION and trace['layers'][0]['layer_id'] == reach.id())
    checks = {item['rule']: item for item in trace['checks']}
    check('the recorded checks describe the actual line output and measured extent',
          checks['geometry']['status'] == 'passed' and checks['geometry']['observed'] == 'line'
          and checks['crs']['observed'] == 'EPSG:2154' and checks['extent']['observed'][2] == reach.extent().xMaximum()
          and checks['feature_count']['observed'] == reach.featureCount())
    connectivity = checks['service_area_connectivity']
    check('the reached network is checked for a single connected component',
          connectivity['status'] == 'passed' and connectivity['observed']['max_components'] == 1)
    invalid = QgsVectorLayer('MultiLineString?crs=EPSG:2154', 'Disconnected result', 'memory')
    disconnected = QgsFeature()
    disconnected.setGeometry(QgsGeometry.fromWkt('MULTILINESTRING ((0 0,1 0),(5 0,6 0))'))
    invalid.dataProvider().addFeatures([disconnected])
    observation = processing_trace.service_area_check({'output': 'OUTPUT_LINES'}, invalid)
    check('the connectivity check identifies a disconnected component inside one area',
          observation['status'] == 'mismatch' and observation['observed']['max_components'] == 2)
    incomplete = QgsVectorLayer('MultiLineString?crs=EPSG:2154', 'Some empty areas', 'memory')
    connected = QgsFeature()
    connected.setGeometry(QgsGeometry.fromWkt('MULTILINESTRING ((0 0,1 0),(1 0,2 0))'))
    incomplete.dataProvider().addFeatures([connected, QgsFeature()])
    observation = processing_trace.service_area_check({'output': 'OUTPUT_LINES'}, incomplete)
    check('an empty area keeps the connectivity check unverified even if another area has connected lines',
          observation['status'] == 'unverified' and observation['observed']['areas_checked'] == 1
          and observation['observed']['empty_areas'] == 1)
    starts = QgsVectorLayer('Point?crs=EPSG:2154&field=type:string', 'Starts on two separate networks', 'memory')
    parameters = {key: value for key, value in plan['parameters'].items() if key != 'START_POINT'}
    points = [(700000, 6600000), (700050, 6600010)]
    if 'POINT_TOLERANCE' in parameters:
        points.append((700000, 6600500))
        parameters['OUTPUT_NON_ROUTABLE'] = True
    for x, y in points:
        feature = QgsFeature(starts.fields())
        feature['type'] = 'source field, not QGIS output classification'
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(x, y)))
        starts.dataProvider().addFeatures([feature])
    starts.updateExtents()
    project.addMapLayer(starts)
    result = run_algorithm('native:serviceareafromlayer', dict(parameters, START_POINTS=starts.id(), OUTPUT=True,
                                                               INCLUDE_BOUNDS=True), record_trace=True)
    multiple = processing_trace.find(result['trace_id'])
    network_checks = {item['rule']: item for item in multiple['checks']}
    check('separate starts are checked individually and boundary points are identified despite a field homonym',
          network_checks['service_area_connectivity']['observed']['areas_checked'] == 2
          and network_checks['service_area_connectivity']['status'] == 'passed'
          and network_checks['service_area_reached_points']['observed'] > 0)
    if parameters.get('OUTPUT_NON_ROUTABLE'):
        check('an unreachable start reported by QGIS is recorded as a discrepancy',
              network_checks['service_area_non_routable']['observed'] == 1
              and network_checks['service_area_non_routable']['status'] == 'mismatch')
    for layer_id in [starts.id(), *(row['layer_id'] for row in result['layers'])]:
        project.removeMapLayer(layer_id)
    share = processing_trace.report_payload(dict(trace, messages=['details at /private/network.gpkg']))
    check('partial declared source coverage remains attached to the resulting Processing run',
          share['sources'][0]['metadata']['extent_relation'] == 'partial'
          and share['sources'][0]['metadata']['requested_bbox'] == [2, 46, 4, 47])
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

    _open_plugin_manager(OldPluginManager, 'QNEAT3')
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
    your_skills_check()
    catalogue_file_check()
    catalogue_fallback_check()
    zonal_statistics_check()
    chain_check()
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
    from filter_mate.filtermate_api.accessors.qgis import QGISFilterMateAccessor
    description = QGISFilterMateAccessor(None, None).describe_algorithm('gdal:translate')
    check('the Agent accessor returns a GDAL description with its external-provider constraints',
          description.id == 'gdal:translate' and description.requires_disk and bool(description.outside_note))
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
    library_model_path = library_model_check(registry, spec, face)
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
    from filter_mate.adapters.public_api.processing_catalogue import catalogue
    visible = {row['id'] for row in catalogue().models()}
    check('clearing the project removes its model from the library and retains the profile model',
          'project:library_model' not in visible and 'model:library_model' in visible)
    library_model_path.unlink()
    imagery_portability_check()
    imagery_portability_check(native_save=True)
    print('All agent Processing checks passed', flush=True)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        traceback.print_exc()
        os._exit(1)
    os._exit(0)
