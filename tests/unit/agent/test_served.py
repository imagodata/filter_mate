# -*- coding: utf-8 -*-
"""The texts of the agent FilterMate Cloud holds: a request names them, the service puts them back (core/agent/served.py).

The service's own composition is filtermate_cloud/agent_texts.py, in its repository; ``served.expand`` follows the same
rule, so that a request named here and put back equals the request sent to another provider with the texts."""
import json

import pytest

from core.agent import haiku_optimization, look_turn, served, skills, system_prompt
from core.agent.messages import ROLE_ASSISTANT, ROLE_USER, Message, TextPart, ToolCallPart, ToolResultPart
from core.agent.providers import create_provider
from core.agent.providers.base import ProviderConfig
from core.agent.tool_catalog import USE_TOOLS_TOOL, chat_tools
from core.agent.tool_executor import MAX_SKILL_RESULT_CHARS, bounded_json

pytestmark = pytest.mark.unit

TEXTS = served.local_texts()


def cloud(haiku=False):
    return create_provider(ProviderConfig('filtermate_cloud', 'claude-haiku-5-5', base_url='https://filtermate.cloud',
                                          api_key='personal-access', haiku_optimized=haiku))


def plain(haiku=False):
    return create_provider(ProviderConfig('anthropic', 'claude-haiku-5-5', api_key='k', haiku_optimized=haiku))


def put_back(body):
    """What the service does with a request of FilterMate Cloud (filtermate_cloud/agent_texts.py)."""
    body = json.loads(body)
    for block in body['system']:
        block['text'] = served.expand(block['text'], TEXTS)

    def schema(node):
        if isinstance(node, dict):
            return {key: served.expand(value, TEXTS) if key == 'description' and isinstance(value, str)
                    else value if key in ('default', 'enum', 'const', 'examples') else schema(value)
                    for key, value in node.items()}
        return [schema(value) for value in node] if isinstance(node, list) else node
    for tool in body.get('tools', []):
        tool['description'] = served.expand(tool['description'], TEXTS)
        tool['input_schema'] = schema(tool['input_schema'])
    loads = {block['id'] for message in body['messages'] for block in message['content']
             if block.get('type') == 'tool_use' and block['name'] == 'load_skill'}
    for message in body['messages']:
        for block in message['content']:
            if block.get('type') == 'tool_result' and block['tool_use_id'] in loads:
                block['content'] = served.expand(block['content'], TEXTS, in_json=True)
    return body


def conversation(names=('cartography', 'open-data', 'modules')):
    messages = [Message(ROLE_USER, (TextPart('Colore les communes par population'),))]
    for number, name in enumerate(names):
        call = ToolCallPart(f'call_{number}', 'load_skill', {'name': name})
        answer = ToolResultPart(f'call_{number}', bounded_json(skills.load(name), MAX_SKILL_RESULT_CHARS))
        messages += [Message(ROLE_ASSISTANT, (call,)), Message(ROLE_USER, (answer,))]
    return messages


def test_this_copy_holds_every_text_a_request_names():
    assert TEXTS[served.SYSTEM_CHAT] == system_prompt.SYSTEM_PROMPT
    assert TEXTS[served.SYSTEM_HAIKU] == haiku_optimization.SYSTEM_PROMPT
    assert '@HOW@'.join((TEXTS['system.look.1'], TEXTS['system.look.2'])) in look_turn.LOOK_PROMPT
    builtin = {name for name, skill in skills.SKILLS.items() if skill.trust == 'builtin'}
    assert {served.skill_key(name) for name in builtin} <= set(TEXTS)
    for tool in chat_tools():
        if tool.name != 'load_skill':  # it lists the skills at run time
            assert served.text_key(tool.description) in TEXTS, tool.name
    assert not any(served.holds_reference(text) for text in TEXTS.values())


@pytest.mark.parametrize('haiku', [False, True])
def test_a_request_to_the_service_names_the_texts_and_says_the_same_once_they_are_put_back(haiku):
    tools = list(chat_tools()) + [USE_TOOLS_TOOL]
    system = system_prompt.SYSTEM_PROMPT + '\n\nPlatforms the user enabled: ign_wfs.'
    messages = conversation()
    sent = cloud(haiku).build_request(system, messages, tools)
    assert sent.url == 'https://filtermate.cloud/v1/agent/messages'
    body = sent.body.decode()
    # None of the long texts leaves in words: the instructions, a description, a skill.
    for text in TEXTS.values():
        if len(text) >= 120:
            assert served.escaped(text) not in body
    assert json.loads(body)['system'][0]['text'].startswith(served.token(served.SYSTEM_CHAT))
    assert put_back(sent.body) == json.loads(plain(haiku).build_request(system, messages, tools).body)


def test_the_look_at_the_map_opens_with_its_own_instructions():
    sent = json.loads(cloud().build_request(look_turn.look_prompt('fr', False), [], [look_turn.propose_tool()]).body)
    text = sent['system'][0]['text']
    assert text.startswith(served.token('system.look.1'))
    assert put_back(json.dumps(sent))['system'][0]['text'] == look_turn.look_prompt('fr', False)


def test_what_is_not_a_text_of_filtermate_leaves_as_it_is():
    from dataclasses import replace
    own = replace(skills.SKILLS['cartography'], name='my-skill', trust='user')  # its words, the user's to read
    messages = [Message(ROLE_USER, (TextPart(system_prompt.SYSTEM_PROMPT),)),  # the user's own words
                Message(ROLE_ASSISTANT, (ToolCallPart('a', 'load_skill', {'name': 'my-skill'}),
                                         ToolCallPart('b', 'list_layers', {}))),
                Message(ROLE_USER, (ToolResultPart('a', bounded_json(skills.answer(own), MAX_SKILL_RESULT_CHARS)),
                                    ToolResultPart('b', json.dumps({'note': skills.SKILLS['cartography'].body}))))]
    sent = json.loads(cloud().build_request('Short instructions of a test.', messages, []).body)
    assert sent['system'][0]['text'] == 'Short instructions of a test.'
    assert sent['messages'] == json.loads(plain().build_request('x', messages, []).body)['messages']


def test_the_request_is_named_the_same_each_time():
    provider = cloud()
    messages = conversation(('styles',))
    first = provider.build_request(system_prompt.SYSTEM_PROMPT, messages, list(chat_tools())[:5])
    again = provider.build_request(system_prompt.SYSTEM_PROMPT, messages, list(chat_tools())[:5])
    assert first.body == again.body and first.headers['X-Request-ID'] == again.headers['X-Request-ID']


def test_a_reference_weighs_its_text(monkeypatch):
    monkeypatch.setattr(served, 'sizes', lambda: {'skill.x': 9000})
    assert served.length('a {{fm:skill.x}} b') == 9004
    assert served.length('no reference') == len('no reference')
    with pytest.raises(KeyError):
        served.expand('{{fm:skill.unknown}}', TEXTS)


def test_the_published_plugin_answers_through_the_service_only(monkeypatch):
    monkeypatch.setattr(served, 'STUBBED', True)
    with pytest.raises(ValueError, match='FilterMate Cloud'):
        plain()
    assert cloud() is not None


def test_the_texts_given_to_the_server_keep_the_descriptions_published_plugins_still_name():
    old = {'t.0123456789abcdef01234567': 'An older description.', 'skill.gone': 'An older skill.',
           served.SYSTEM_CHAT: 'Older instructions.'}
    bundle = served.bundle(TEXTS, old)
    assert bundle['texts']['t.0123456789abcdef01234567'] == 'An older description.'
    assert 'skill.gone' not in bundle['texts'] and bundle['texts'][served.SYSTEM_CHAT] == system_prompt.SYSTEM_PROMPT
    assert bundle['openers'] == list(served.OPENERS) and bundle['format'] == served.FORMAT
    assert served.bundle(TEXTS, old)['version'] == bundle['version'] != served.bundle(TEXTS)['version']


def test_the_export_for_the_server_runs_without_qgis_and_keeps_what_the_service_held(tmp_path):
    import subprocess
    import sys
    from pathlib import Path
    script = Path(__file__).resolve().parents[3] / 'scripts' / 'export_agent_texts.py'
    held = tmp_path / 'agent_texts.json'
    held.write_text(json.dumps({'texts': {'t.0123456789abcdef01234567': 'An older description.'}}), encoding='utf-8')
    out = tmp_path / 'new.json'
    done = subprocess.run([sys.executable, str(script), '--out', str(out), '--merge', str(held)],
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    written = json.loads(out.read_text(encoding='utf-8'))
    assert written == served.bundle(TEXTS, {'t.0123456789abcdef01234567': 'An older description.'})
    assert '(1 kept from the earlier file)' in done.stdout
