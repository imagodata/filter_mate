"""The chat offers dataset guidance without enabling a network tool."""
import json
from types import SimpleNamespace

import pytest

from .test_agent_chat_lifecycle import _module, controller, ctrl_module, dock  # noqa: F401

pytestmark = pytest.mark.unit


@pytest.mark.parametrize('catalogue_disabled', [False, True])
def test_dataset_guidance_without_sources_respects_the_catalogue_tool_rule(
        ctrl_module, controller, monkeypatch, catalogue_disabled):
    monkeypatch.setattr(controller, '_accessor', lambda: SimpleNamespace(configured_domains=lambda: {}))
    monkeypatch.setattr(ctrl_module, 'qgis_databases', lambda: ())
    monkeypatch.setattr(ctrl_module, '_holds_web_service_layers', lambda: False)
    _module(monkeypatch, '.adapters.agent.chart_renderer', available=lambda: False)
    _module(monkeypatch, '.adapters.public_api.gui_control', chat_handlers=lambda: {})
    values = SimpleNamespace(**vars(ctrl_module.load_settings()))
    values.enabled_sources = []
    values.rules = {'agent_options': 'never'} if catalogue_disabled else {}
    tools, _handlers, _connectors = controller.tools_and_handlers(values)
    names = {tool.name for tool in tools}
    assert not {'search_datasets', 'check_dataset_file', 'search_open_data', 'search_imagery', 'add_service_layer'} & names
    loader = next(tool for tool in tools if tool.name == 'load_skill')
    assert ('datasets' in loader.input_schema['properties']['name']['enum']) is (not catalogue_disabled)
    assert 'find-skills' in loader.input_schema['properties']['name']['enum']


@pytest.mark.parametrize('sources, rules, offered', [
    (['ign_wfs'], {}, False),
    (['datagouv'], {}, True),
    (['datagouv'], {'search_open_data': 'never'}, False),
    (['datagouv'], {'search_open_data': 'never', 'check_dataset_file': 'allow'}, True),
])
def test_file_check_needs_an_enabled_file_catalogue(ctrl_module, controller, monkeypatch, sources, rules, offered):
    monkeypatch.setattr(controller, '_accessor', lambda: SimpleNamespace(configured_domains=lambda: {}))
    monkeypatch.setattr(ctrl_module, 'qgis_databases', lambda: ())
    monkeypatch.setattr(ctrl_module, '_holds_web_service_layers', lambda: False)
    _module(monkeypatch, '.adapters.agent.chart_renderer', available=lambda: False)
    _module(monkeypatch, '.adapters.public_api.gui_control', chat_handlers=lambda: {})
    values = SimpleNamespace(**vars(ctrl_module.load_settings()))
    values.enabled_sources = sources
    values.rules = rules
    tools, _, _ = controller.tools_and_handlers(values)
    assert ('check_dataset_file' in {tool.name for tool in tools}) is offered


def test_service_action_shows_the_server_count_and_the_small_sample_separately(ctrl_module, controller):
    tool = next(spec for spec in ctrl_module.chat_tools() if spec.name == 'search_open_data')
    controller._tools = {tool.name: tool}
    params = {'platform': 'ign_wfs', 'query': 'BDTOPO_V3:batiment', 'area': [4.99, 47.23, 5.03, 47.27]}
    call = ctrl_module.ToolCallPart('check', tool.name, params)
    row = {'metadata': {'requested_bbox': params['area']}, 'availability': {
        'status': 'sample_readable', 'server_count': 120, 'features_read': 1}}
    receipt = ctrl_module.ToolResultPart('check', json.dumps({'datasets': [row]}))
    controller._log_action(call, receipt, 'Check', keep=False)
    detail = controller.panel.add_action.call_args.args[2]
    assert 'Features reported by the service (120)' in detail and 'Sampled features (1)' in detail
    assert 'Full coverage unverified' in detail and '4.99, 47.23, 5.03, 47.27' in detail

    row['availability'] = {'status': 'not_checked'}
    receipt = ctrl_module.ToolResultPart('search', json.dumps({'datasets': [row]}))
    assert not controller._catalogue_check_detail(receipt)


def test_catalogue_search_card_names_both_portals_and_preserves_a_failed_lookup(ctrl_module, controller):
    tool = next(spec for spec in ctrl_module.chat_tools() if spec.name == 'search_datasets')
    controller._tools = {tool.name: tool}
    params = {'platform': 'datagouv', 'query': 'bâtiments Dijon 2025',
              'fallback': {'platform': 'opendatasoft', 'year': 2025}}
    call = ctrl_module.ToolCallPart('lookup', tool.name, params)
    receipt = ctrl_module.ToolResultPart('lookup', json.dumps({
        'platform': 'datagouv', 'requested_year': 2025,
        'primary': {'status': 'no_match_in_results', 'returned_periods': ['2023']},
        'fallback': {'platform': 'opendatasoft', 'status': 'unavailable'},
    }))
    controller._log_action(call, receipt, controller._describe(call), keep=False)
    label, _, detail, *_ = controller.panel.add_action.call_args.args
    assert 'datagouv' in label and 'fallback to opendatasoft' in label
    assert 'datagouv · Year 2025 absent from the returned results' in detail
    assert 'opendatasoft · Catalogue unavailable, year 2025 unverified' in detail
    assert 'datagouv · Declared dates in 2023' in detail


def test_imagery_search_card_shows_the_transmitted_extent_even_without_scenes(ctrl_module, controller):
    tool = next(spec for spec in ctrl_module.chat_tools() if spec.name == 'search_imagery')
    controller._tools = {tool.name: tool}
    call = ctrl_module.ToolCallPart('stac', tool.name, {'platform': 'copernicus_dataspace', 'area': 'view'})
    receipt = ctrl_module.ToolResultPart('stac', json.dumps({
        'requested_bbox': [4.94, 47.26, 4.96, 47.28], 'datasets': [], 'count': 0,
        'fallback': {'platform': 'earth_search', 'status': 'unavailable'},
    }))
    controller._log_action(call, receipt, 'Search imagery', keep=False)
    detail = controller.panel.add_action.call_args.args[2]
    assert 'Service request area (EPSG:4326) · 4.94, 47.26, 4.96, 47.28' in detail
    assert 'Fallback catalogue earth_search unavailable' in detail
    preview = ctrl_module.ToolResultPart('verify', json.dumps({'datasets': [{'availability': {'status': 'sample_readable'}}]}))
    assert not controller._imagery_search_detail(preview)


@pytest.mark.parametrize('web_enabled, forbidden', [(False, False), (True, False), (True, True)])
@pytest.mark.parametrize('tool_name', ['search_data_sources', 'search_skills', 'search_processing_extensions'])
def test_web_search_never_grants_dataset_download_access(
        ctrl_module, controller, monkeypatch, web_enabled, forbidden, tool_name):
    monkeypatch.setattr(controller, '_accessor', lambda: SimpleNamespace(configured_domains=lambda: {}))
    monkeypatch.setattr(ctrl_module, 'qgis_databases', lambda: ())
    monkeypatch.setattr(ctrl_module, '_holds_web_service_layers', lambda: False)
    _module(monkeypatch, '.adapters.agent.chart_renderer', available=lambda: False)
    _module(monkeypatch, '.adapters.public_api.gui_control', chat_handlers=lambda: {})
    calls = []
    def handlers(*args, **kwargs):
        calls.append(kwargs)
        return {}
    monkeypatch.setattr(ctrl_module, 'build_handlers', handlers)
    values = SimpleNamespace(**vars(ctrl_module.load_settings()))
    values.enabled_sources = ['web_search'] if web_enabled else []
    values.rules = {tool_name: 'never'} if forbidden else {}
    tools, _, _ = controller.tools_and_handlers(values)
    names = {tool.name for tool in tools}
    assert (tool_name in names) is (web_enabled and not forbidden)
    assert not {'search_datasets', 'check_dataset_file', 'search_open_data', 'add_service_layer'} & names
    assert calls[-1]['allow_remote_sources'] is False
