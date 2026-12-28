"""The microphone of the draft, on real Qt widgets: the first way there is before any choice (the system, Whisper,
FilterMate Cloud), and the recording sent to FilterMate Cloud with the session of the account, its refusals said in
the words of the agent's."""
import importlib
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from .test_speech_whisper_qt import WAV, Panel, controller, speech, until

pytestmark = pytest.mark.unit
settings_module = importlib.import_module(speech.__package__.replace('.ui.widgets', '.adapters.agent') + '.speech_settings')
base = importlib.import_module(speech.__package__.replace('.ui.widgets', '.core.agent.providers') + '.base')


class Capture:
    def __init__(self, started, _error, _limit, _parent):
        self.started, self.cancelled = started, False

    def start(self, _device):
        self.started()

    def stop(self):
        return WAV

    def cancel(self):
        self.cancelled = True

    def deleteLater(self):
        pass


def _voice(monkeypatch, values, *, default='system', signed_in=False, factory=None):
    monkeypatch.setattr(controller, 'load_speech_settings', lambda: values)
    monkeypatch.setattr(controller, 'cloud_signed_in', lambda: signed_in)
    monkeypatch.setattr(controller, 'cloud_takes_dictation', lambda: True)
    monkeypatch.setattr(controller.AgentSpeechController, '_default_service', staticmethod(lambda: default))
    panel = Panel()
    capture = MagicMock(side_effect=Capture)
    voice = controller.AgentSpeechController(SimpleNamespace(panel=panel), capture_factory=capture,
                                             request_factory=factory)
    return voice, panel, capture


def test_before_any_choice_the_dictation_of_the_system_comes_first_without_a_dialog(monkeypatch):
    voice, panel, capture = _voice(monkeypatch, speech.SpeechSettings(), default='system')
    opened = MagicMock()
    monkeypatch.setattr(voice, 'settings', opened)
    voice.toggle()
    opened.assert_not_called()
    capture.assert_not_called()
    assert panel.set_status.called and panel._speech_state == 'idle'
    voice.close()
    panel.close()


@pytest.mark.parametrize('default', ['whisper', 'cloud'])
def test_before_any_choice_a_way_that_needs_a_yes_opens_the_settings(monkeypatch, default):
    voice, panel, capture = _voice(monkeypatch, speech.SpeechSettings(), default=default)
    opened = MagicMock()
    monkeypatch.setattr(voice, 'settings', opened)
    voice.toggle()
    opened.assert_called_once()
    capture.assert_not_called()
    voice.close()
    panel.close()


def test_the_cloud_without_a_session_says_so_before_recording(monkeypatch):
    values = speech.SpeechSettings(service='cloud', accepted_target='cloud')
    voice, panel, capture = _voice(monkeypatch, values, signed_in=False)
    voice.toggle()
    capture.assert_not_called()
    said = panel.set_status.call_args
    assert 'Sign in to FilterMate Cloud' in said.args[0] and said.kwargs.get('error')
    voice.close()
    panel.close()


def test_the_cloud_receives_the_recording_with_a_fresh_token_and_the_text_goes_to_the_draft(monkeypatch):
    sent = []

    def factory(request, callback, _parent, describe=None, renewed=None):
        sent.append((request, describe, renewed))
        return SimpleNamespace(abort=lambda: None, callback=callback)

    values = speech.SpeechSettings(service='cloud', accepted_target='cloud', language='fr')
    voice, panel, _capture = _voice(monkeypatch, values, signed_in=True, factory=factory)
    monkeypatch.setattr(settings_module, 'cloud_account', lambda: (
        'https://api.filtermate.cloud', lambda refused='': 'second-token' if refused == 'first-token' else 'first-token'))
    voice.toggle()
    assert panel._speech_state == 'recording'
    voice.toggle()
    request, describe, renewed = sent[0]
    assert request.url == 'https://api.filtermate.cloud/v1/audio/transcriptions?language=fr'
    assert request.headers['Authorization'] == 'Bearer first-token' and request.body == WAV
    assert describe is controller.cloud_refusal
    again = renewed()  # the session refused: the same recording, with another token in place of that one
    assert (again.url, again.body, again.headers['Authorization']) == (request.url, WAV, 'Bearer second-token')
    voice._request.callback('Filtrer les communes', '')
    assert panel.input.toPlainText() == 'Filtrer les communes' and panel._speech_state == 'idle'
    panel.send_requested.assert_not_called()
    voice.close()
    panel.close()


def _said_without_recording(voice, panel, capture):
    capture.assert_not_called()
    assert voice._capture is None and panel._speech_state == 'idle' and panel.set_status.call_args.kwargs.get('error')
    voice.close()
    panel.close()
    return panel.set_status.call_args.args[0]


def test_a_cloud_without_dictation_says_so_before_recording(monkeypatch):
    """The user spoke for up to two minutes before the service said it transcribed nothing."""
    values = speech.SpeechSettings(service='cloud', accepted_target='cloud')
    voice, panel, capture = _voice(monkeypatch, values, signed_in=True)
    monkeypatch.setattr(controller, 'cloud_takes_dictation', lambda: False)
    voice.toggle()
    said = _said_without_recording(voice, panel, capture)
    assert 'does not transcribe dictation yet' in said and 'Whisper' in said


def test_a_session_that_is_over_says_so_before_recording(monkeypatch):
    def ended():
        raise ValueError('Your Cloud session expired. Sign in again.')
    values = speech.SpeechSettings(service='cloud', accepted_target='cloud')
    voice, panel, capture = _voice(monkeypatch, values, signed_in=True)
    monkeypatch.setattr(controller, 'cloud_takes_dictation', ended)
    voice.toggle()
    assert 'session expired' in _said_without_recording(voice, panel, capture)


@pytest.mark.parametrize('ends', ['offered', 'refused', 'unreachable'])
def test_cancelled_while_the_service_is_asked_the_microphone_stays_closed(monkeypatch, ends):
    values = speech.SpeechSettings(service='cloud', accepted_target='cloud')
    voice, panel, capture = _voice(monkeypatch, values, signed_in=True)

    def asked():  # Cancel is clicked in the event loop of the wait
        assert panel._speech_state == 'recording'
        voice.cancel()
        if ends == 'unreachable':
            raise ValueError('FilterMate Cloud could not be reached. Check your connection, then try again.')
        return ends == 'offered'
    monkeypatch.setattr(controller, 'cloud_takes_dictation', asked)
    voice.toggle()
    capture.assert_not_called()
    panel.set_status.assert_not_called()
    assert panel._speech_state == 'idle'
    voice.close()
    panel.close()


def test_a_late_answer_of_the_service_leaves_the_recording_started_since(monkeypatch):
    values = speech.SpeechSettings(service='cloud', accepted_target='cloud')
    voice, panel, capture = _voice(monkeypatch, values, signed_in=True)
    calls = []

    def asked():
        calls.append(1)
        if len(calls) == 1:  # cancelled, then asked again, before the first answer comes
            voice.cancel()
            voice.toggle()
            raise ValueError('FilterMate Cloud could not be reached. Check your connection, then try again.')
        return True
    monkeypatch.setattr(controller, 'cloud_takes_dictation', asked)
    voice.toggle()
    capture.assert_called_once()
    assert panel._speech_state == 'recording' and voice._capture is not None and not voice._capture.cancelled
    panel.set_status.assert_not_called()
    voice.close()
    panel.close()


def test_a_session_that_ended_keeps_the_recording_from_leaving(monkeypatch):
    factory = MagicMock()
    values = speech.SpeechSettings(service='cloud', accepted_target='cloud')
    voice, panel, _capture = _voice(monkeypatch, values, signed_in=True, factory=factory)

    def ended():
        raise ValueError('Your Cloud session expired. Sign in again.')
    monkeypatch.setattr(settings_module, 'cloud_account', lambda: ('https://api.filtermate.cloud', ended))
    voice.toggle()
    voice.toggle()
    factory.assert_not_called()
    assert 'session expired' in panel.set_status.call_args.args[0] and panel._speech_state == 'idle'
    voice.close()
    panel.close()


@pytest.mark.parametrize('ended', [False, True])
@pytest.mark.parametrize('again', [False, True])
def test_a_dictation_cancelled_while_its_session_is_renewed_sends_and_says_nothing(monkeypatch, ended, again):
    """The renewal lets the event loop run: « Cancel » there, then another recording, which goes on."""
    factory = MagicMock()
    values = speech.SpeechSettings(service='cloud', accepted_target='cloud')
    voice, panel, _capture = _voice(monkeypatch, values, signed_in=True, factory=factory)

    def token():
        assert panel._speech_state == 'transcribing'
        voice.toggle()
        if again:
            voice.toggle()
        if ended:
            raise ValueError('Your Cloud session expired. Sign in again.')
        return 'token'
    monkeypatch.setattr(settings_module, 'cloud_account', lambda: ('https://api.filtermate.cloud', token))
    voice.toggle()
    voice.toggle()
    factory.assert_not_called()
    assert panel._speech_state == ('recording' if again else 'idle') and (voice._capture is not None) is again
    assert not [call for call in panel.set_status.call_args_list if call.kwargs.get('error')]
    voice.close()
    panel.close()


def test_a_cloud_without_the_route_offers_the_two_other_ways():
    for error in (base.error_from_response(404, b'{"detail":"Not Found"}'),
                  base.error_from_response(503, b'{"error":{"code":"speech_not_configured"}}')):
        said = controller.cloud_refusal(error)
        assert 'does not transcribe dictation yet' in said and 'Whisper' in said


@pytest.mark.parametrize('status, code', [(415, 'invalid_audio'), (422, 'invalid_audio'), (422, 'invalid_language')])
def test_a_recording_the_cloud_cannot_read_is_said_without_its_code(status, code):
    said = controller.cloud_refusal(base.error_from_response(status, ('{"error":{"code":"%s"}}' % code).encode()))
    assert 'could not read this recording' in said and code not in said


def test_a_refusal_for_the_account_is_said_in_the_words_of_the_agent():
    said = controller.cloud_refusal(base.error_from_response(402, b'{"error":{"code":"quota_exhausted"}}'))
    assert said and 'HTTP' not in said and 'quota_exhausted' not in said
