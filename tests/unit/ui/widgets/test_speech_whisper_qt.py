"""Real Qt process and controller lifecycle: offline transcription, cancellation, and editable drafts."""
import importlib
import sys
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from tests.unit.adapters import test_speech_whisper as worker_tests
from .test_agent_speech_dialog_qt import _APP, QtCore, QtWidgets, speech

pytestmark = pytest.mark.unit
adapter = importlib.import_module(speech.__package__.replace('.ui.widgets', '.adapters.agent') + '.speech_whisper')
controller = importlib.import_module(speech.__package__.replace('.widgets', '.controllers') + '.agent_speech')
WAV = b'RIFF' + b'1234WAVE' + b'a' * 64
engine = worker_tests.engine  # pytest discovers the shared deterministic engine fixture
run_worker = worker_tests.run_worker


def until(predicate):
    deadline = time.monotonic() + 5
    while not predicate() and time.monotonic() < deadline:
        _APP.processEvents()
        time.sleep(0.005)
    assert predicate(), 'the asynchronous speech operation did not finish'


def test_real_qt_process_passes_audio_through_stdin_and_returns_a_transcript(engine):
    run_worker(engine, '--prepare').check_returncode()
    answers = []
    job = adapter.WhisperJob(lambda text, error: answers.append((text, error)), folder=engine,
                             python=sys.executable, wav=WAV, language='fr')
    until(lambda: bool(answers))
    assert answers == [('Bonjour monde', '')] and job._wav == b''
    assert not list(engine.rglob('*.wav'))


def test_cancelling_a_running_recognition_kills_it_and_never_delivers_a_late_transcript(engine):
    run_worker(engine, '--prepare').check_returncode()
    (engine / 'packages/faster_whisper/__init__.py').write_text('''
import time
class WhisperModel:
    def __init__(self, *args, **kwargs): pass
    def transcribe(self, *args, **kwargs):
        time.sleep(30)
        return [], None
''', encoding='utf-8')
    answers = []
    job = adapter.WhisperJob(lambda *args: answers.append(args), folder=engine, python=sys.executable, wav=WAV)
    until(lambda: job._process.state() == QtCore.QProcess.ProcessState.Running)
    job.abort()
    assert job._process.state() == QtCore.QProcess.ProcessState.NotRunning
    assert not answers and job._wav == b''


def test_missing_python_returns_to_the_user_with_one_failure(engine):
    answers = []
    job = adapter.WhisperJob(lambda *args: answers.append(args), folder=engine,
                             python=str(engine / 'missing-python'), wav=WAV)
    until(lambda: bool(answers))
    assert len(answers) == 1 and 'Could not start Python' in answers[0][1] and job._over


class Panel(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self._speech_state = 'idle'
        self.draft_request = ''
        self.input = QtWidgets.QPlainTextEdit(self)
        self.set_status = MagicMock()
        self.send_requested = MagicMock()

    def set_speech_state(self, state, *_args, **_kwargs):
        self._speech_state = state

    def insert_draft_text(self, text):
        self.input.insertPlainText(text)


def test_system_dictation_focuses_the_draft_without_recording_or_downloading(monkeypatch):
    values = speech.SpeechSettings(service='system', accepted_target='system')
    monkeypatch.setattr(controller, 'load_speech_settings', lambda: values)
    panel = Panel()
    capture = MagicMock()
    voice = controller.AgentSpeechController(SimpleNamespace(panel=panel), capture_factory=capture)
    voice.toggle()
    capture.assert_not_called()
    assert voice._capture is None and voice._request is None and panel._speech_state == 'idle'
    assert panel.input.toPlainText() == '' and panel.set_status.called
    panel.send_requested.assert_not_called()
    voice.close()
    panel.close()


def test_whisper_controller_inserts_the_result_into_the_existing_draft_without_sending(monkeypatch, engine):
    run_worker(engine, '--prepare').check_returncode()
    values = speech.SpeechSettings(service='whisper', accepted_target='whisper:base', language='fr')
    monkeypatch.setattr(controller, 'load_speech_settings', lambda: values)
    monkeypatch.setattr(adapter, 'installed', lambda: True)
    real_job = adapter.WhisperJob
    monkeypatch.setattr(adapter, 'WhisperJob', lambda callback, parent, **kwargs:
                        real_job(callback, parent, folder=engine, python=sys.executable, **kwargs))

    class Capture(QtCore.QObject):
        def __init__(self, started, _error, _limit, parent):
            super().__init__(parent)
            self.started = started

        def start(self, _device):
            self.started()

        def stop(self):
            return WAV

    panel = Panel()
    panel.input.setPlainText('Note : ')
    cursor = panel.input.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    panel.input.setTextCursor(cursor)
    voice = controller.AgentSpeechController(SimpleNamespace(panel=panel), capture_factory=Capture)
    voice.toggle()
    assert panel._speech_state == 'recording'
    voice.toggle()
    assert panel._speech_state == 'transcribing'
    until(lambda: panel._speech_state == 'idle')
    assert panel.input.toPlainText() == 'Note : Bonjour monde'
    panel.send_requested.assert_not_called()
    voice.close()
    panel.close()


def test_the_dictations_of_one_draft_open_one_request_of_the_cloud(monkeypatch):
    values = speech.SpeechSettings(service='cloud', accepted_target='https://cloud.example')
    settings = importlib.import_module(controller.__package__.replace('.ui.controllers', '.adapters.agent') + '.speech_settings')
    monkeypatch.setattr(settings, 'cloud_account', lambda: ('https://cloud.example', lambda: 'token'))
    panel, sent = Panel(), []
    voice = controller.AgentSpeechController(SimpleNamespace(panel=panel), request_factory=lambda request, done, _parent, **_more: (
        sent.append((request, done)) or MagicMock()))

    def dictate(text, error=''):
        voice._settings, voice._capture = values, SimpleNamespace(stop=lambda: WAV, deleteLater=lambda: None)
        voice.transcribe()
        sent[-1][1](text, error)
        return sent[-1][0].headers['X-Agent-Request']

    failed = dictate('', 'refused')
    assert panel.draft_request == ''  # nothing was added to the draft
    first = dictate('Filter the roads')
    assert first != failed and panel.draft_request == first
    assert dictate(' of Toulouse') == first == panel.draft_request
    panel.draft_request = ''  # sent
    assert dictate('Another one') != first
    panel.draft_request = ''  # sent too, then dictated with Whisper: nothing of the Cloud opens this one
    values = speech.SpeechSettings(service='whisper', accepted_target='whisper:base')
    whisper = []
    monkeypatch.setattr(adapter, 'WhisperJob', lambda done, parent, **kwargs: whisper.append(done) or MagicMock())
    voice._settings, voice._capture = values, SimpleNamespace(stop=lambda: WAV, deleteLater=lambda: None)
    voice.transcribe()
    whisper[-1]('On this computer', '')
    assert panel.draft_request == '' and 'On this computer' in panel.input.toPlainText()
    voice.close()
    panel.close()
