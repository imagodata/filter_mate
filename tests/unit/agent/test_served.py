# -*- coding: utf-8 -*-
"""The texts of the agent FilterMate Cloud holds: a request names them, the service puts them back (core/agent/served.py).

The service's own composition is filtermate_cloud/agent_texts.py, in its repository; ``served.expand`` follows the same
rule, so that a request named here and put back equals the request that would hold the texts."""
import json

import pytest

from core.agent import compaction, haiku_optimization, look_turn, notes, served, skills, system_prompt
from core.agent.messages import (
    ROLE_ASSISTANT, ROLE_USER, STOP_TOOL_USE, Message, TextPart, ToolCallPart, ToolResultPart, TurnComplete, Usage,
)
from core.agent.providers import create_provider
from core.agent.providers.anthropic_messages import AnthropicProvider
from core.agent.providers.base import ProviderConfig
from core.agent.session import AgentSession
from core.agent.tool_catalog import USE_TOOLS_TOOL, chat_tools, load_catalog
from core.agent.tool_executor import MAX_SKILL_RESULT_CHARS, bounded_json

pytestmark = pytest.mark.unit

TEXTS = served.local_texts()


def cloud(haiku=False):
    return create_provider(ProviderConfig('claude-haiku-5-5', base_url='https://filtermate.cloud',
                                          api_key='personal-access', haiku_optimized=haiku))


def plain(haiku=False):
    return AnthropicProvider(ProviderConfig('claude-haiku-5-5', api_key='k', haiku_optimized=haiku))


def put_back(body):
    """What the service does with a request of FilterMate Cloud (filtermate_cloud/agent_texts.py): the same rules."""
    body = json.loads(body)
    for block in body['system']:
        block['text'] = served.TOKEN_PATTERN.sub(
            lambda match: TEXTS[match.group(1)] if match.group(1).startswith('system.') else match.group(0),
            block['text'])

    def described(text):
        return TEXTS[text[5:-2]] if served.TOKEN_PATTERN.fullmatch(text) and text.startswith('{{fm:t.') else text

    def schema(node, names=False):
        if isinstance(node, dict):
            if names:
                return {key: schema(value) for key, value in node.items()}
            return {key: described(value) if key == 'description' and isinstance(value, str)
                    else value if key in ('default', 'enum', 'const', 'examples')
                    else schema(value, key in ('properties', 'patternProperties', '$defs', 'definitions'))
                    for key, value in node.items()}
        return [schema(value) for value in node] if isinstance(node, list) else node
    for tool in body.get('tools', []):
        tool['description'] = described(tool['description'])
        tool['input_schema'] = schema(tool['input_schema'])
    latest = {}
    for message in body['messages']:
        beside = message['role'] == 'user' and any(block.get('type') == 'tool_result' for block in message['content'])
        for block in message['content']:
            if beside and block.get('type') == 'text':
                block['text'] = served.TOKEN_PATTERN.sub(
                    lambda match: TEXTS[match.group(1)] if match.group(1).startswith('note.') else match.group(0),
                    block['text'])
            elif block.get('type') == 'tool_use':
                latest[block['id']] = block['input'].get('name') if block['name'] == 'load_skill' else None
            elif block.get('type') == 'tool_result' and latest.get(block['tool_use_id']):
                name = latest[block['tool_use_id']]
                block['content'] = served.TOKEN_PATTERN.sub(
                    lambda match: served.escaped(TEXTS[match.group(1)]) if served.of_skill(match.group(1), name)
                    else match.group(0), block['content'])
    return body


def conversation(names=('cartography', 'open-data', 'modules')):
    messages = [Message(ROLE_USER, (TextPart('Colore les communes par population'),))]
    for number, name in enumerate(names):
        call = ToolCallPart(f'call_{number}', 'load_skill', {'name': name})
        answer = ToolResultPart(f'call_{number}', bounded_json(skills.load(name), MAX_SKILL_RESULT_CHARS))
        messages += [Message(ROLE_ASSISTANT, (call,)), Message(ROLE_USER, (answer,))]
    return messages


def test_this_copy_holds_every_text_a_request_names():
    opening = served.openers()
    assert [TEXTS[key] for key in opening[:2]] == [system_prompt.SYSTEM_PROMPT, haiku_optimization.SYSTEM_PROMPT]
    assert TEXTS[opening[2]] == look_turn.LOOK_PROMPT.partition('@HOW@')[0]
    builtin = {name: skill for name, skill in skills.SKILLS.items() if skill.trust == 'builtin'}
    for name, skill in builtin.items():
        assert served.skill_key(name, served.skill_text(skill.body)) in TEXTS, name
    for tool in chat_tools():
        if tool.name != 'load_skill':  # it lists the skills at run time
            assert served.text_key(tool.description) in TEXTS, tool.name
    assert not any(served.holds_reference(text) for text in TEXTS.values())


def test_a_key_names_one_version_of_its_text():
    assert served.skill_key('styles', 'a') != served.skill_key('styles', 'b')
    assert served.of_skill(served.skill_key('styles', 'a'), 'styles')
    assert not served.of_skill(served.skill_key('styles', 'a'), 'style')
    assert not served.of_skill('skill.styles.x.y', 'styles')
    # A property named "default" is a schema: its description is a text of ours (set_form).
    assert 'Expression: now(), @user_account_name, $area, \'text\'' in TEXTS.values()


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
    assert json.loads(body)['system'][0]['text'].startswith(served.token(served.openers()[0]))  # the chat's
    assert put_back(sent.body) == json.loads(plain(haiku).build_request(system, messages, tools).body)


def test_the_look_at_the_map_opens_with_its_own_instructions():
    sent = json.loads(cloud().build_request(look_turn.look_prompt('fr', False), [], [look_turn.propose_tool()]).body)
    text = sent['system'][0]['text']
    assert text.startswith(served.token(served.openers()[2]))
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


def test_a_text_weighs_what_it_takes_where_it_stands(monkeypatch):
    """2026-12-26: a skill was counted without its escapes, and the published copy shortened a conversation at another
    turn than a copy that holds the words."""
    texts = served.local_texts()
    monkeypatch.setattr(served, 'sizes', lambda: {key: served.weight(key, text) for key, text in texts.items()})
    longer = 0
    for key, text in texts.items():
        in_json = key.startswith(('skill.', 't.'))
        named, words = ({'text': served.token(key)}, {'text': text}) if in_json else (served.token(key), text)
        if in_json:
            named, words = (json.dumps(value, ensure_ascii=False) for value in (named, words))
        assert served.length(named) == len(words), key
        longer += served.weight(key, text) > len(text)
    assert longer > len(skills.SKILLS) / 2


def test_a_reference_weighs_its_text(monkeypatch):
    monkeypatch.setattr(served, 'sizes', lambda: {'skill.x.0': 9000})
    assert served.length('a {{fm:skill.x.0}} b') == 9004
    assert served.length('a {{fm:skill.y.0}} b') == len('a {{fm:skill.y.0}} b')  # not ours: as written
    assert served.length('no reference') == len('no reference')
    with pytest.raises(KeyError):
        served.expand('{{fm:skill.unknown.0}}', TEXTS)


def test_words_that_are_not_the_plugins_never_leave_as_a_reference():
    reference = served.token(served.openers()[0])
    system = system_prompt.SYSTEM_PROMPT + '\n\nPlatforms: my ' + reference + ' and {{fm:t.x}} and {{fm:'
    sent = json.loads(cloud().build_request(system, [], []).body)['system'][0]['text']
    assert sent.startswith(reference) and sent.count('{{fm:') == 1
    assert sent.endswith('Platforms: my {{ fm:' + reference[5:] + ' and {{ fm:t.x}} and {{ fm:')
    # The published plugin keeps its own references, and only those of their place.
    keep = served.neutral('{{fm:skill.a.0}} {{fm:skill.b.0}}', lambda key: key == 'skill.a.0')
    assert keep == '{{fm:skill.a.0}} {{ fm:skill.b.0}}'


def test_every_note_is_a_text_of_the_service_the_published_copy_can_name():
    texts = (*notes.IN_INSTRUCTIONS, *notes.BESIDE_ANSWERS)
    assert len(set(texts)) == len(texts) == len(served._note_texts())
    for text in texts:  # served_stubs.ANYWHERE; no blank to fill, no space a join would move
        assert len(text) >= 40 and text == text.strip() and '{' not in text, text
    names = {tool.name for tool in (*load_catalog(), *chat_tools())}
    assert set(notes.READ_GUIDANCE) | set(notes.RESULT_GUIDANCE) <= names
    held = {value for value in vars(notes).values() if isinstance(value, str) and ' ' in value and value != notes.__doc__
            and not value.startswith('/')}
    assert held <= set(texts), 'a note that is in neither list is not named in the published plugin'


def test_the_notes_leave_named_and_say_the_same_once_they_are_put_back():
    def chat(provider):
        session = AgentSession(provider, list(chat_tools()), system_prompt.SYSTEM_PROMPT)
        session.add_user_text('Exporte les communes filtrées dans un ZIP GeoPackage')
        session._requested_reads, session._zip_pending = {'search_datasets'}, True
        first = session.next_request()
        for number, (name, answer) in enumerate((('processing_history', {'status': 'no_recorded_run'}),
                                                 ('apply_filter', {'success': True}))):
            call = ToolCallPart(f'c{number}', name, {})
            session.accept_turn(TurnComplete(Message(ROLE_ASSISTANT, (call,)), STOP_TOOL_USE, Usage()))
            session.add_tool_results([ToolResultPart(f'c{number}', json.dumps(answer))])
        session._summary_only = True
        return first, session.next_request()
    seen = 0
    for sent, words in zip(chat(cloud()), chat(plain())):
        text = json.loads(sent.body)
        text = '\n'.join([text['system'][0]['text'], *(block.get('text', '') for message in text['messages'][1:]
                                                       for block in message['content'])])
        seen += text.count('{{fm:system.note.') + text.count('{{fm:note.')
        assert not [note for note in served._note_texts().values() if note in text]
        assert put_back(sent.body) == json.loads(words.body)
    # The read and the ZIP; then the summary, the findings, their guidance, no report, the ZIP that is due.
    assert seen == 2 + 5


def test_only_the_notes_of_the_plugin_leave_as_references(monkeypatch):
    note, key = notes.ZIP_DUE, served.note_key(notes.ZIP_DUE)
    answer = ToolResultPart('a', '{}')
    asked = Message(ROLE_USER, (TextPart(f'My {served.token(key)} {note}'),))  # the user's own words
    beside = Message(ROLE_USER, (answer, TextPart(f'{note}\nLayer {served.token("system.chat.0")} {served.token("note.0")}')))
    named = served.tokenized_messages([asked, beside])
    assert named[0].parts[0].text == f'My {{{{ fm:{key}}}}} {note}'
    assert named[1].parts == (answer, TextPart(f'{served.token(key)}\nLayer {{{{ fm:system.chat.0}}}} '))
    # A conversation of the published plugin, opened again in this copy: the note it named is one this copy holds.
    again = Message(ROLE_USER, (answer, TextPart(f'{served.token(key)} Two layers.')))
    assert served.tokenized_messages([again]) == [again]
    # The published plugin keeps its own; one of an earlier version, in a conversation opened again, is taken out.
    monkeypatch.setattr(served, 'sizes', lambda: {key: len(note)})
    monkeypatch.setattr(served, '_note_texts', dict)
    kept = Message(ROLE_USER, (answer, TextPart(f'{served.token(key)} Two layers. {served.token("note.0123")}')))
    assert served.tokenized_messages([kept])[0].parts[1].text == f'{served.token(key)} Two layers. '
    # And it weighs its words in the history.
    assert compaction._size(Message(ROLE_USER, (TextPart(served.token(key)),))) == len(note)


def sentences(module):
    """The texts of a module of 40 characters and more (served_stubs.ANYWHERE), its docstrings left out, each whole:
    the pieces of a sum or of an f-string together, "{}" for what it is filled with."""
    import ast
    from pathlib import Path

    tree = ast.parse(Path(module.__file__).read_text(encoding='utf-8'))
    docs = {id(node.body[0].value) for node in ast.walk(tree)
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef)) and isinstance(node.body[0], ast.Expr)}

    def words(node):
        if isinstance(node, ast.Constant):
            return node.value if isinstance(node.value, str) and id(node) not in docs else None
        if isinstance(node, ast.JoinedStr):
            return ''.join(words(piece) or '{}' for piece in node.values)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            pieces = words(node.left), words(node.right)
            return ''.join(piece or '{}' for piece in pieces) if any(pieces) else None
        return None

    found, left = set(), [tree]
    while left:
        node = left.pop()
        text = words(node)
        if text is None:
            left.extend(ast.iter_child_nodes(node))
        elif len(text) >= 40 and ' ' in text:
            found.add(text)
    return found


def test_what_the_chat_tells_the_model_is_written_in_the_notes():
    """A sentence for the model written in the code that sends it is in words in the published plugin (notes.py). Those
    left have a blank to fill, or say what the plugin did."""
    from core.agent import session
    assert sentences(session) == {
        session.TURNS_LEFT_NOTE, session.INTERRUPTED_NOTE, session.IMAGE_GONE, session.NOT_RUN, session.FORGOTTEN_NOTE, session.FORGOTTEN_SKILL,
        'The instructions are already in this conversation.', 'The response ended without a complete turn.'}
    assert {text[:40] for text in sentences(compaction)} == {
        'Earlier in this conversation, shortened ', ' | skills requested (reload if needed): ',
        '(Result of {} characters taken out to sa', '(The user changed, turned off or removed'}


def test_an_answer_of_load_skill_is_the_one_of_the_latest_call_of_its_id():
    body = served.escaped(skills.SKILLS['styles'].body.rstrip('\n'))
    messages = conversation(('styles',))
    # Ollama numbers its calls again in every turn: call_0 answers list_layers here, not load_skill.
    messages += [Message(ROLE_ASSISTANT, (ToolCallPart('call_0', 'list_layers', {}),)),
                 Message(ROLE_USER, (ToolResultPart('call_0', '{"note": "%s"}' % body),))]
    named = served.tokenized_messages(messages)
    assert body not in named[2].parts[0].content and named[4] is messages[4]
    assert put_back(cloud().build_request(system_prompt.SYSTEM_PROMPT, messages, []).body)['messages'] == \
        json.loads(plain().build_request('x', messages, []).body)['messages']


def test_the_texts_given_to_the_server_keep_those_published_plugins_still_name():
    old = {'format': served.FORMAT, 'openers': ['system.chat.0000', 'system.gone.1111'],
           'texts': {'t.0123456789abcdef01234567': 'An older description.', 'skill.styles.0000': 'Older.',
                     'system.chat.0000': 'Older instructions.'}}
    bundle = served.bundle(TEXTS, served.openers(), old)
    assert {key: bundle['texts'][key] for key in old['texts']} == old['texts']
    assert bundle['openers'] == sorted({'system.chat.0000', *served.openers()})  # one whose text is gone is not
    assert all(bundle['texts'][key] == text for key, text in TEXTS.items()) and bundle['format'] == served.FORMAT
    assert served.bundle(TEXTS, served.openers(), old)['version'] == bundle['version']
    assert bundle['version'] != served.bundle(TEXTS, served.openers())['version']


def test_the_export_for_the_server_runs_without_qgis_and_keeps_what_the_service_held(tmp_path):
    import subprocess
    import sys
    from pathlib import Path
    script = Path(__file__).resolve().parents[3] / 'scripts' / 'export_agent_texts.py'
    held = tmp_path / 'agent_texts.json'
    earlier = {'format': served.FORMAT, 'openers': [], 'texts': {'t.0123456789abcdef01234567': 'An older one.'}}
    held.write_text(json.dumps(earlier), encoding='utf-8')
    out = tmp_path / 'new.json'

    def run(*merge):
        return subprocess.run([sys.executable, str(script), '--out', str(out), *merge],
                              capture_output=True, text=True, timeout=120)
    done = run('--merge', str(held))
    assert done.returncode == 0, done.stderr
    assert json.loads(out.read_text(encoding='utf-8')) == served.bundle(TEXTS, served.openers(), earlier)
    assert '(1 kept from the earlier file)' in done.stdout
    # A file to merge that cannot be read stops it: written without, the file would drop published texts.
    out.unlink()
    assert run('--merge', str(tmp_path / 'missing.json')).returncode == 2 and not out.exists()
