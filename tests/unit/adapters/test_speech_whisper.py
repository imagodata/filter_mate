"""Exercise the isolated worker protocol without downloading models or importing native libraries into QGIS."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest

pytestmark = pytest.mark.unit
WORKER = Path(__file__).resolve().parents[3] / 'adapters/agent/_whisper_worker.py'
spec = importlib.util.spec_from_file_location('fm_whisper_worker_test', WORKER)
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)


@pytest.fixture
def engine(tmp_path):
    """A deterministic engine behind the real isolated subprocess boundary."""
    package = tmp_path / 'packages/faster_whisper'
    package.mkdir(parents=True)
    (package / '__init__.py').write_text('''
import os
from pathlib import Path
from types import SimpleNamespace

class WhisperModel:
    def __init__(self, path, **options):
        assert options['device'] == 'cpu' and options['compute_type'] == 'int8'
        assert options['local_files_only'] is True
        assert (Path(path) / 'model.bin').read_bytes() == b'model'

    def transcribe(self, audio, **options):
        assert os.environ['HF_HUB_OFFLINE'] == '1'
        assert os.environ['HF_HUB_DISABLE_IMPLICIT_TOKEN'] == '1'
        assert audio.read() == b'RIFF' + b'1234WAVE' + b'a' * 64
        assert options['language'] == 'fr'
        return iter([SimpleNamespace(text=' Bonjour '), SimpleNamespace(text=' monde ')]), None
''', encoding='utf-8')
    (package / 'utils.py').write_text('''
from pathlib import Path
def download_model(repository, *, output_dir, revision, use_auth_token):
    assert repository == 'Systran/faster-whisper-base'
    assert revision == 'ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66'
    assert use_auth_token is False
    folder = Path(output_dir)
    folder.mkdir(exist_ok=True)
    for name in ('model.bin', 'tokenizer.json', 'config.json', 'vocabulary.txt'):
        (folder / name).write_bytes(b'model')
''', encoding='utf-8')
    (package / 'audio.py').write_text(
        'def decode_audio(audio):\n    assert audio.read(4) == b"RIFF"\n', encoding='utf-8')
    return tmp_path


def run_worker(folder, operation, audio=None):
    return subprocess.run([sys.executable, '-I', '-S', str(WORKER), operation, str(folder), 'fr'], input=audio,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10)


def test_preparation_downloads_the_pinned_model_and_only_then_marks_it_ready(engine):
    assert not worker.ready(engine)
    result = run_worker(engine, '--prepare')
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {'text': 'ready'} and worker.ready(engine)
    (engine / 'model/model.bin').unlink()
    assert not worker.ready(engine)


def test_transcription_is_offline_in_memory_and_returns_only_editable_text(engine):
    run_worker(engine, '--prepare').check_returncode()
    result = run_worker(engine, '--transcribe', b'RIFF' + b'1234WAVE' + b'a' * 64)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {'text': 'Bonjour monde'}
    assert not list(engine.rglob('*.wav'))


def test_a_partial_install_never_downloads_during_transcription(engine):
    result = run_worker(engine, '--transcribe', b'RIFF' + b'1234WAVE' + b'a' * 64)
    assert result.returncode != 0 and 'not installed' in json.loads(result.stdout)['error']
    assert not (engine / 'model').exists() and not (engine / 'ready').exists()


def test_failed_model_validation_never_marks_an_installation_ready(engine):
    (engine / 'packages/faster_whisper/__init__.py').write_text(
        'class WhisperModel:\n    def __init__(self, *args, **kwargs):\n        raise ValueError("bad model")\n',
        encoding='utf-8')
    result = run_worker(engine, '--prepare')
    assert result.returncode != 0 and 'bad model' in json.loads(result.stdout)['error']
    assert not worker.ready(engine)
