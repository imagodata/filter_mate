# -*- coding: utf-8 -*-
"""Model capabilities and the actual payload of the optional effort control."""
import json

import pytest

from core.agent.providers import create_provider
from core.agent.providers.base import ProviderConfig
from core.agent.providers.effort import effort_levels, valid_effort

pytestmark = pytest.mark.unit


@pytest.mark.parametrize('model,levels', [
    ('claude-haiku-5-5', ('low', 'medium', 'high', 'xhigh', 'max')),
    ('claude-sonnet-5-6-20261201', ('low', 'medium', 'high', 'xhigh', 'max')),
    ('claude-sonnet-5-5', ('low', 'medium', 'high', 'xhigh', 'max')),  # kept by the service for the settings of before
    ('claude-haiku-4-5', ()),
    ('claude-opus-5-5', ()),
    ('claude-unknown', ()),
    ('gpt-5.4', ()),  # a model typed that the service does not have
])
def test_only_known_model_controls_are_offered(model, levels):
    assert effort_levels(model) == levels


def test_unsupported_or_stale_effort_is_the_provider_default():
    assert valid_effort('claude-opus-5-5', 'max') == ''
    assert valid_effort('claude-sonnet-5-6', 'extreme') == ''
    assert valid_effort('claude-haiku-5-5', None) == ''
    assert valid_effort('gpt-4o', 'high') == ''


def test_selected_effort_uses_the_wire_format():
    provider = create_provider(ProviderConfig('claude-haiku-5-5', effort='xhigh'))
    assert json.loads(provider.build_request('S', [], []).body)['output_config'] == {'effort': 'xhigh'}


@pytest.mark.parametrize('model', ['claude-haiku-4-5', 'gpt-4o'])
def test_an_unsupported_model_never_receives_an_effort_parameter(model):
    provider = create_provider(ProviderConfig(model, effort='high'))
    assert 'output_config' not in json.loads(provider.build_request('S', [], []).body)


def test_automatic_omits_the_parameter_instead_of_forcing_a_level():
    provider = create_provider(ProviderConfig('claude-haiku-5-5'))
    assert 'output_config' not in json.loads(provider.build_request('S', [], []).body)
