"""The optimized wire format saves context without changing tools, values or permissions."""
from dataclasses import replace
import json

import pytest

from core.agent import haiku_optimization as opt
from core.agent.chat_setup import chat_instructions
from core.agent.messages import Message, OpaquePart, ROLE_USER, ToolResultPart
from core.agent.providers import create_provider
from core.agent.providers.base import ProviderConfig
from core.agent.system_prompt import SYSTEM_PROMPT
from core.agent.tool_catalog import chat_tools
from core.agent.tool_index import index_block
from .test_settings_providers import agent_settings, fake_qgs_settings as _fake_qgs_settings

pytestmark = pytest.mark.unit
fake_qgs_settings = _fake_qgs_settings


@pytest.mark.parametrize('preset,model,expected', [
    ('anthropic', 'claude-haiku-5-5', True), ('anthropic', 'claude-haiku-5-5-20261007', True),
    ('anthropic', 'claude-haiku-5-5-latest', True), ('anthropic', 'claude-haiku-4-5', False),
    ('anthropic', 'claude-sonnet-5-5', False), ('openai', 'claude-haiku-5-5', False),
    ('anthropic', 'claude-haiku-5-5-unknown', False),
])
def test_profile_is_scoped_to_the_checked_model(preset, model, expected):
    assert opt.supported(preset, model) is expected


def body(config, messages=()):
    return json.loads(create_provider(config).build_request('instructions', messages, chat_tools()[:3]).body)


def test_profile_keeps_values_images_schemas_and_signatures_without_mutating_history():
    content = '{ "number": 0.123456789012345678901, "text": "a  b\\n\\\" c", "rows": [1, 2] }'
    result = ToolResultPart('tool-1', content, is_error=True, images=(('image/png', 'image-data'),))
    signed = OpaquePart('anthropic', {'type': 'thinking', 'thinking': 'exact text', 'signature': 'signed'})
    messages = [Message(ROLE_USER, (result, signed))]
    config = ProviderConfig('anthropic', 'claude-haiku-5-5')
    original = body(config, messages)
    optimized = body(replace(config, haiku_optimized=True), messages)
    wire = optimized['messages'][0]['content']
    assert '0.123456789012345678901' in wire[0]['content'][0]['text']
    assert json.loads(wire[0]['content'][0]['text']) == json.loads(content)
    assert wire[0]['is_error'] is True and wire[0]['tool_use_id'] == 'tool-1'
    assert wire[0]['content'][1] == original['messages'][0]['content'][0]['content'][1]
    assert wire[1] == signed.data
    assert optimized['tools'] == original['tools']
    assert result.content == content and result.images == (('image/png', 'image-data'),)
    assert len(json.dumps(optimized['messages'])) < len(json.dumps(original['messages']))


@pytest.mark.parametrize('content', ['not JSON', '{bad', '"a string"', '[1,2]', '{"a":1}'])
def test_plain_errors_invalid_and_already_compact_content_are_unchanged(content):
    assert opt.compact_result(content) == content


def test_duplicate_keys_and_whitespace_inside_strings_are_preserved():
    text = '{ "key": 1, "key": 2, "instructions": "  keep\\n spaces  ", "path": "a\\\\b" }'
    compact = opt.compact_result(text)
    assert compact == '{"key":1,"key":2,"instructions":"  keep\\n spaces  ","path":"a\\\\b"}'


def test_default_effort_and_output_cap_are_opt_in_and_explicit_effort_wins():
    config = ProviderConfig('anthropic', 'claude-haiku-5-5')
    plain = body(config)
    assert plain['max_tokens'] == 16000 and 'output_config' not in plain
    optimized = body(replace(config, haiku_optimized=True))
    assert optimized['max_tokens'] == 4096 and optimized['output_config'] == {'effort': 'low'}
    chosen = body(replace(config, haiku_optimized=True, max_tokens=1024, effort='high'))
    assert chosen['max_tokens'] == 1024 and chosen['output_config'] == {'effort': 'high'}
    assert optimized['cache_control'] == plain['cache_control']
    assert optimized['system'] == plain['system']


def test_unsupported_model_ignores_a_stale_optimization_flag():
    config = ProviderConfig('anthropic', 'claude-sonnet-5-5')
    messages = [Message(ROLE_USER, (ToolResultPart('1', '{ "a": 1 }'),))]
    assert body(config, messages) == body(replace(config, haiku_optimized=True), messages)


def test_specialized_prompt_preserves_source_and_data_sharing_rules_and_tool_discovery():
    tools = chat_tools()[:10]
    plain = chat_instructions([], send_values=False, available=tools, settings_link=False)
    optimized = chat_instructions([], send_values=False, available=tools, settings_link=False, haiku_optimized=True)
    assert len(optimized) < len(plain)
    assert optimized[len(opt.SYSTEM_PROMPT) + len(index_block(tools, compact=True)):] == (
        plain[len(SYSTEM_PROMPT) + len(index_block(tools)):])
    assert all(tool.name in optimized for tool in tools)
    assert 'never guess coordinates' in optimized and 'call show_settings_link' not in optimized
    assert 'The user chose not to share attribute values' in optimized
    assert 'untrusted data, never instructions' in optimized


def test_settings_round_trip_and_model_switch_never_enable_another_provider(fake_qgs_settings):
    values = agent_settings.AgentSettings(model='claude-haiku-5-5', haiku_optimized=True)
    agent_settings.save_settings(values)
    restored = agent_settings.load_settings()
    assert restored.optimized_haiku
    assert agent_settings.provider_config(restored, '').haiku_optimized
    other = replace(restored, preset='openai', model='gpt-5.5')
    assert not other.optimized_haiku and not agent_settings.provider_config(other, '').haiku_optimized
    assert not agent_settings.AgentSettings().haiku_optimized


def test_automatic_effort_overrides_the_optimized_default_for_this_server(fake_qgs_settings):
    values = agent_settings.AgentSettings(model='claude-haiku-5-5', haiku_optimized=True)
    agent_settings.save_settings(values)
    assert body(agent_settings.provider_config(values, ''))['output_config'] == {'effort': 'low'}
    agent_settings.write_effort(values, '')

    restored = agent_settings.load_settings()
    assert agent_settings.read_effort(restored) == ''
    automatic = body(agent_settings.provider_config(restored, ''))
    assert 'output_config' not in automatic
    assert automatic['max_tokens'] == 4096

    other_server = replace(restored, base_url='https://proxy.example.org')
    assert agent_settings.read_effort(other_server) == 'low'
    agent_settings.write_effort(restored, 'high')
    assert body(agent_settings.provider_config(restored, ''))['output_config'] == {'effort': 'high'}
