import importlib
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from .test_agent_chat_lifecycle import _PKG, _load, _module, controller, ctrl_module, dock  # noqa: F401

pytestmark = pytest.mark.unit


@pytest.fixture(params=['search_data_sources', 'search_skills'])
def search(ctrl_module, controller, monkeypatch, request):
    module = importlib.import_module(_PKG + '.core.agent.source_search')
    call = MagicMock(return_value={'results': [{'url': 'https://geo.example.org/wfs', 'verified': False}]})
    _module(monkeypatch, '.adapters.agent.source_search', **{request.param: call})
    values = SimpleNamespace(**vars(ctrl_module.load_settings()))
    monkeypatch.setattr(ctrl_module, 'load_settings', lambda: values)
    return SimpleNamespace(ctrl=controller, run=getattr(controller, f'_{request.param}_tool'), call=call,
                           values=values, error=module.SourceSearchError)


def test_disabled_web_search_is_refused_even_if_its_handler_is_called_directly(search, ctrl_module):
    with pytest.raises(ctrl_module.ToolFailure, match='disabled'):
        search.run({'query': 'public GIS SKILL.md'})
    search.call.assert_not_called()


def test_enabled_search_returns_candidates_without_activating_any_of_them(search):
    search.values.enabled_sources = ['web_search']
    answer = search.run({'query': 'public GIS SKILL.md'})
    assert answer['results'][0]['verified'] is False
    search.call.assert_called_once_with('public GIS SKILL.md', 5)
    assert search.values.enabled_sources == ['web_search']


def test_a_blocked_search_has_no_fake_results_and_only_offers_a_browser_link(search, ctrl_module):
    search.values.enabled_sources = ['web_search']
    search.call.side_effect = search.error('browser check')
    with pytest.raises(ctrl_module.ToolFailure, match='browser check'):
        search.run({'query': 'public GIS SKILL.md'})
    search.ctrl.panel.add_link.assert_called_once()
    assert callable(search.ctrl.panel.add_link.call_args.args[1])


def test_official_plugin_candidate_opens_its_page_only_on_click(ctrl_module, controller, monkeypatch):
    official = 'https://plugins.qgis.org/plugins/QNEAT3/'
    hits = [{'plugin_id': 'QNEAT3', 'title': 'QNEAT3', 'version': '1.0.8', 'url': official, 'verified': False,
             'local_plugin': {'listed': False, 'loaded': False}},
            {'plugin_id': 'QNEAT3', 'title': 'Other page', 'url': 'https://other.example.net/plugins/QNEAT3/'}]
    search = MagicMock(return_value={'results': hits})
    _module(monkeypatch, '.adapters.agent.source_search', search_processing_extensions=search)
    _module(monkeypatch, '.ui.controllers.agent_processing', plugin_state_label=MagicMock(return_value='Plugin missing'))
    values = SimpleNamespace(**vars(ctrl_module.load_settings()))
    values.enabled_sources = ['web_search']
    monkeypatch.setattr(ctrl_module, 'load_settings', lambda: values)
    open_url = MagicMock()
    monkeypatch.setattr(sys.modules['qgis.PyQt.QtCore'], 'QUrl', str, raising=False)
    monkeypatch.setattr(sys.modules['qgis.PyQt.QtGui'], 'QDesktopServices',
                        SimpleNamespace(openUrl=open_url), raising=False)

    answer = controller._search_processing_extensions_tool({'query': 'isochrones', 'source': 'qgis_plugins'})
    assert answer['results'][0]['verified'] is False
    search.assert_called_once_with('isochrones', 5, 'qgis_plugins')
    open_url.assert_not_called()
    controller.panel.add_link.assert_called_once()
    label, click = controller.panel.add_link.call_args.args
    assert label == 'QNEAT3 · 1.0.8 · plugins.qgis.org · Plugin missing'
    assert controller.panel.add_link.call_args.kwargs['tooltip'] == official
    click()
    open_url.assert_called_once_with(official)


def test_source_suggestion_only_opens_a_prefilled_form_after_the_user_clicks(controller, monkeypatch):
    open_settings = MagicMock()
    monkeypatch.setattr(controller, 'open_settings', open_settings)
    controller._settings_link_tool({'target': 'sources', 'source': {
        'address': 'https://geo.example.org/ows?service=WFS&request=GetCapabilities', 'title': 'Water data'}})
    open_settings.assert_not_called()
    label, click = controller.panel.add_link.call_args.args
    assert 'Water data' in label
    click()
    open_settings.assert_called_once_with(tab='sources', source_draft={
        'address': 'https://geo.example.org/ows', 'kind': 'wfs', 'title': 'Water data'})


def test_a_source_draft_is_refused_for_other_settings_tabs(controller, ctrl_module):
    with pytest.raises(ctrl_module.ToolFailure):
        controller._settings_link_tool({'target': 'provider', 'source': {'address': 'https://example.org/wfs'}})
    controller.panel.add_link.assert_not_called()


@pytest.fixture
def adapter(ctrl_module, monkeypatch):
    http = _module(monkeypatch, '.adapters.agent.bounded_http', fetch=MagicMock(),
                   HttpFailure=type('HttpFailure', (Exception,), {}))
    module = _load(monkeypatch, 'adapters.agent.source_search', 'adapters/agent/source_search.py')
    return module, http


def test_network_search_is_bounded_and_visits_only_the_search_provider(adapter):
    module, http = adapter
    http.fetch.return_value = SimpleNamespace(status=200, content=(
        b'<a class="result__a" href="https://geo.example.org/wfs">WFS</a>'
        b'<a class="result__snippet">Reference data</a>'))
    answer = module.search_data_sources('water WFS Belgium')
    assert answer['results'][0]['url'] == 'https://geo.example.org/wfs'
    http.fetch.assert_called_once()
    args, kwargs = http.fetch.call_args
    assert args[0].startswith('https://html.duckduckgo.com/html/?')
    assert kwargs['max_bytes'] <= 2 * 1024 * 1024 and kwargs['timeout_ms'] <= 20_000


def test_skill_search_returns_candidate_links_without_treating_them_as_data_sources(adapter):
    module, http = adapter
    skill_url = 'https://github.com/example/skills/blob/main/dataviz/SKILL.md'
    http.fetch.return_value = SimpleNamespace(status=200, content=(
        f'<a class="result__a" href="{skill_url}">Charts skill</a>'
        '<a class="result__snippet">Interactive visualization</a>').encode())
    answer = module.search_skills('dataviz interactive charts SKILL.md', 3)
    assert answer['results'] == [{'url': skill_url, 'title': 'Charts skill',
                                  'description': 'Interactive visualization', 'verified': False}]
    assert 'No skill was installed or loaded' in answer['note']
    http.fetch.assert_called_once()
    assert http.fetch.call_args.args[0].startswith('https://html.duckduckgo.com/html/?')


@pytest.mark.parametrize(('known', 'loaded'), [(False, False), (True, False), (True, True)])
def test_processing_search_reads_the_qgis_catalogue_for_the_running_version(adapter, monkeypatch, known, loaded):
    from qgis.core import Qgis

    module, http = adapter
    monkeypatch.setattr(Qgis, 'QGIS_VERSION_INT', 34415, raising=False)
    registry = MagicMock(return_value=({'QNEAT3'} if known else set(), {'QNEAT3'} if loaded else set()))
    _module(monkeypatch, '.adapters.public_api.processing_tools', python_plugin_registry=registry)
    http.fetch.return_value = SimpleNamespace(status=200, content=(
        b'<plugins><pyqgis_plugin name="QNEAT3" version="1.0.8"><description>Isochrone polygons</description>'
        b'<download_url>https://plugins.qgis.org/plugins/QNEAT3/version/1.0.8/download/</download_url>'
        b'<author_name>QNEAT maintainer</author_name><qgis_minimum_version>3.0</qgis_minimum_version>'
        b'<qgis_maximum_version>3.99</qgis_maximum_version>'
        b'<external_dependencies>matplotlib</external_dependencies></pyqgis_plugin>'
        b'<pyqgis_plugin name="QNEAT3" version="1.1.dev"><experimental>True</experimental>'
        b'<download_url>https://plugins.qgis.org/plugins/QNEAT3/version/1.1.dev/download/</download_url>'
        b'</pyqgis_plugin></plugins>'))
    answer = module.search_processing_extensions('isochrone', 2, 'qgis_plugins')
    assert answer['results'] == [{'url': 'https://plugins.qgis.org/plugins/QNEAT3/', 'title': 'QNEAT3',
                                  'description': 'Isochrone polygons', 'plugin_id': 'QNEAT3', 'version': '1.0.8',
                                  'publisher': 'QNEAT maintainer',
                                  'citation': '[QNEAT3](https://plugins.qgis.org/plugins/QNEAT3/)',
                                  'local_plugin': {'listed': known, 'loaded': loaded},
                                  'qgis_min': '3.0', 'qgis_max': '3.99', 'dependencies': 'matplotlib', 'verified': False}]
    http.fetch.assert_called_once()
    assert http.fetch.call_args.args[0] == 'https://plugins.qgis.org/plugins/plugins.xml?qgis=3.44'
    registry.assert_called_once_with()


def test_processing_search_on_hub_distinguishes_models_and_scripts_from_other_resources(adapter):
    module, http = adapter
    http.fetch.return_value = SimpleNamespace(status=200, content=(
        b'{"results":[{"name":"Hydrology","resource_type":"Model","file":"https://hub.qgis.org/media/model.model3"},'
        b'{"name":"Hydrology style","resource_type":"Style","file":"https://hub.qgis.org/media/style.xml"},'
        b'{"name":"Hydrology script","resource_type":"ProcessingScript","file":"https://example.com/script.py"}]}'))
    answer = module.search_processing_extensions('hydrology', 3, 'qgis_hub')
    assert [(row['title'], row['resource_type']) for row in answer['results']] == [('Hydrology', 'Model')]
    http.fetch.assert_called_once()
    assert http.fetch.call_args.args[0].startswith('https://hub.qgis.org/api/v1/resources/')


def test_processing_search_on_github_only_queries_public_repository_metadata(adapter):
    module, http = adapter
    http.fetch.return_value = SimpleNamespace(status=200, content=(
        b'{"items":[{"full_name":"root676/QNEAT","html_url":"https://github.com/root676/QNEAT"}]}'))
    answer = module.search_processing_extensions('isochrone', 3, 'github')
    assert answer['results'][0]['url'] == 'https://github.com/root676/QNEAT'
    http.fetch.assert_called_once()
    assert http.fetch.call_args.args[0] == (
        'https://api.github.com/search/repositories?q=QGIS+isochrone+in%3Aname%2Cdescription%2Creadme&per_page=3')


@pytest.mark.parametrize('code', [202, 302, 403, 429, 500])
@pytest.mark.parametrize('search_name', ['search_data_sources', 'search_skills'])
def test_http_failure_never_follows_redirects_or_claims_results(adapter, code, search_name):
    module, http = adapter
    http.fetch.return_value = SimpleNamespace(status=code, content=b'challenge')
    with pytest.raises(module.SourceSearchError, match='HTTP'):
        getattr(module, search_name)('public GIS SKILL.md')
    http.fetch.assert_called_once()


@pytest.mark.parametrize('search_name', ['search_data_sources', 'search_skills'])
def test_invalid_arguments_and_transport_cancellation_have_no_fallback_requests(adapter, search_name):
    module, http = adapter
    search = getattr(module, search_name)
    for query, limit in [('', 2), ('public data', 0)]:
        with pytest.raises(module.SourceSearchError):
            search(query, limit)
    http.fetch.assert_not_called()
    http.fetch.side_effect = http.HttpFailure('stopped')
    with pytest.raises(module.SourceSearchError, match='stopped'):
        search('public data')
    http.fetch.assert_called_once()
