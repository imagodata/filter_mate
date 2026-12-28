# -*- coding: utf-8 -*-
"""The texts of the agent named in the copy of the plugin that is zipped for FilterMate Cloud (scripts/served_stubs.py).

The copy must send the service, byte for byte, what this repository sends, and hold none of the texts in words."""
import ast
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

from core.agent import served, skills

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / 'scripts' / 'served_stubs.py'


def _script():
    spec = importlib.util.spec_from_file_location('served_stubs', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


stubs = _script()
LONG = 'Read the layers of the project and say which ones are filtered, with their expression.'
SHORT = 'Layer name'
SWAPS = {LONG: '{{fm:t.long}}', SHORT: '{{fm:t.short}}', 'Up to 5 rows': '{{fm:t.rows}}'}


def test_a_description_is_named_where_the_code_writes_it():
    source = ('TOOL = ToolSpec(name="list", description=(\n'
              '    "Read the layers of the project and say which ones are filtered, "\n'
              '    "with their expression."),  # a comment between the pieces goes with them\n'
              '    input_schema={"properties": {"layer": {"type": "string", "description": "Layer name"}}})\n')
    out, named = stubs.stub_source(source.encode(), SWAPS)
    tree = ast.parse(out)
    values = [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)]
    assert '{{fm:t.long}}' in values and '{{fm:t.short}}' in values
    assert LONG not in out.decode() and 'Layer name' not in out.decode()
    assert [where for _line, where, _reference in named] == ['description', 'description']


def test_the_words_of_an_argument_stay_where_they_are_not_a_description():
    source = 'LABEL = "Layer name"\nNOTE = "Read the layers of the project and say which ones are filtered, with their expression."\n'
    out, named = stubs.stub_source(source.encode(), SWAPS)
    assert 'LABEL = "Layer name"' in out.decode()  # a word the user may read elsewhere
    assert "NOTE = '{{fm:t.long}}'" in out.decode()  # a whole long text: named wherever it is
    assert named == [(2, 'text', '{{fm:t.long}}')]


def test_a_description_the_code_composes_is_worked_out_in_its_module():
    module = types.ModuleType('agent.example')
    module.MAX = 5
    source = ('def tool():\n'
              '    return dict(description=f"Up to {MAX} rows")\n'
              'def other(count):\n'
              '    return dict(description=f"Up to {count} rows")\n')
    out, named = stubs.stub_source(source.encode(), SWAPS, module)
    assert "description='{{fm:t.rows}}'" in out.decode()
    assert 'f"Up to {count} rows"' in out.decode()  # needs its call: not ours to know, left (the check finds it)
    assert len(named) == 1
    # Without the module, only the texts written out.
    assert stubs.stub_source(source.encode(), SWAPS)[1] == []


def test_the_columns_of_a_line_with_accents_are_bytes():
    source = 'x = {"é": "à", "description": "Layer name"}\n'
    out, _named = stubs.stub_source(source.encode(), SWAPS)
    assert out.decode() == 'x = {"é": "à", "description": \'{{fm:t.short}}\'}\n'


def test_a_skill_keeps_its_header_and_names_its_instructions():
    name = 'cartography'
    path = ROOT / 'skills' / name / 'SKILL.md'
    text = path.read_text(encoding='utf-8')
    stubbed = stubs.stub_skill(text, served, skills)
    parsed, before = skills.parse(stubbed), skills.parse(text)
    assert (parsed.name, parsed.title, parsed.summary, parsed.tools, parsed.requires) == \
        (before.name, before.title, before.summary, before.tools, before.requires)
    assert served.skill_text(parsed.body) == served.token(served.skill_key(name, served.skill_text(before.body)))
    assert stubs.stub_skill(text.replace(f'name: {name}', 'name: not-ours', 1), served, skills) is None


def test_the_catalogue_names_descriptions_and_leaves_values():
    catalog = {'generated_by': 'x', 'tools': [{'name': 'a', 'description': LONG, 'input_schema': {
        'properties': {'description': {'type': 'string', 'description': SHORT}},
        'default': {'description': SHORT}}}]}
    out = json.loads(stubs.stub_catalog(json.dumps(catalog), SWAPS, served))
    tool = out['tools'][0]
    assert tool['description'] == '{{fm:t.long}}'
    assert tool['input_schema']['properties']['description']['description'] == '{{fm:t.short}}'  # a property named so
    assert tool['input_schema']['default'] == {'description': SHORT}  # a value, never a schema


def test_a_file_that_repeats_a_text_is_found_and_a_sentence_shared_is_not(tmp_path):
    text = ('The first sentence of this skill is long enough to be looked for. The second one is long enough too, '
            'and it ends here. The third one closes the instructions of this skill.')
    (tmp_path / 'copy.md').write_text(text, encoding='utf-8')
    (tmp_path / 'tool.py').write_text('raise ValueError("The second one is long enough too, and it ends here.")\n',
                                      encoding='utf-8')
    (tmp_path / 'catalog.json').write_text(json.dumps({'d': 'x ' + text.replace('first', '"first"')}), encoding='utf-8')
    found = stubs._left_in_words(tmp_path, {'skill.x.0': text.replace('first', '"first"'), 'skill.y.0': text})
    assert found == {'catalog.json': ['skill.x.0', 'skill.y.0'], 'copy.md': ['skill.x.0', 'skill.y.0']}


def test_a_copy_of_the_plugin_is_named_and_sends_what_the_repository_sends(tmp_path):
    copy = tmp_path / 'filter_mate'
    for package in ('core', 'filtermate_core'):  # what core/agent imports
        shutil.copytree(ROOT / package, copy / package, ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copytree(ROOT / 'skills', copy / 'skills', ignore=shutil.ignore_patterns('__pycache__', 'export', 'evals.json'))
    shutil.copy(ROOT / 'metadata.txt', copy)

    def run(*more):
        return subprocess.run([sys.executable, '-B', str(SCRIPT), str(copy), *more], capture_output=True, text=True,
                              timeout=300)
    done = run()
    assert done.returncode == 0, done.stderr[-3000:]
    assert 'holds none of the texts in words' in done.stdout
    # A skill and a description are read inside a JSON string: their line breaks and quotes are written with two characters.
    assert json.loads((copy / 'core' / 'agent' / 'served_sizes.json').read_text(encoding='utf-8')) == \
        {key: len(json.dumps(text, ensure_ascii=False)) - 2 if key.startswith(('skill.', 't.')) else len(text)
         for key, text in served.local_texts().items()}
    assert served.token(served.openers()[0]) in (copy / 'core' / 'agent' / 'system_prompt.py').read_text(encoding='utf-8')
    assert not list(copy.rglob('__pycache__'))
    # The guard of the Python package (scripts/build_wheel.sh): the named copy may go, not one that says a text again.
    assert run('--publishable').returncode == 0
    repeated = copy / 'repeated.md'
    repeated.write_text(max(served.local_texts().values(), key=len), encoding='utf-8')
    refused = run('--publishable')
    assert refused.returncode == 1 and 'repeated.md holds words of' in refused.stderr
    repeated.unlink()
    # The accepted way of publish_pypi.sh --from: it goes to the builder (a stand-in here, nothing built nor sent).
    held_texts = tmp_path / 'texts.json'
    held_texts.write_text(json.dumps({'format': served.FORMAT, 'texts': served.local_texts()}), encoding='utf-8')
    subprocess.run(['git', 'init', '-q'], cwd=copy, check=True)
    subprocess.run(['git', 'add', '-A'], cwd=copy, check=True)
    tools, mark = tmp_path / 'tools', tmp_path / 'called'
    tools.mkdir()
    (tools / 'uv').write_text(f'#!/bin/sh\necho uv >> "{mark}"\nexit 1\n', encoding='utf-8')
    (tools / 'uv').chmod(0o755)
    env = {**os.environ, 'PATH': f'{tools}{os.pathsep}{Path(sys.executable).parent}{os.pathsep}{os.environ["PATH"]}'}
    publish = ['bash', str(ROOT / 'scripts' / 'publish_pypi.sh'), '--from', str(copy), '--dry-run']
    without = subprocess.run(publish, capture_output=True, text=True, env=env, timeout=300, check=False)
    assert without.returncode == 1 and '--served' in without.stderr and not mark.exists()
    subprocess.run(publish + ['--served', str(held_texts)], capture_output=True, text=True, env=env, timeout=300,
                   check=False)
    assert mark.exists()
    # Run again on a copy that is named already: the repository holds the texts, the copy none; it says so.
    held = tmp_path / 'held.json'
    held.write_text(json.dumps({'format': served.FORMAT, 'texts': {}}), encoding='utf-8')
    again = run('--served', str(held))
    assert again.returncode == 1 and 'lacks' in again.stderr


def test_the_repository_itself_is_never_named():
    done = subprocess.run([sys.executable, '-B', str(SCRIPT), str(ROOT)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 2 and 'not a copy' in done.stderr
