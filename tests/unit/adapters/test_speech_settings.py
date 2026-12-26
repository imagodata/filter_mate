"""Microphone preferences: no key of their own any more, the key of an earlier version forgotten, FilterMate Cloud
reached with the session of the agent's account."""
import importlib
import json
import sys
import types
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit


@pytest.fixture
def settings(monkeypatch):
    root = Path(__file__).resolve().parents[3]
    package = 'fm_speech_settings_test'
    for suffix in ('', '.core', '.core.agent', '.adapters', '.adapters.agent'):
        module = types.ModuleType(package + suffix)
        module.__path__ = [str(root.joinpath(*suffix.strip('.').split('.'))) if suffix else str(root)]
        monkeypatch.setitem(sys.modules, package + suffix, module)
    module = importlib.import_module(package + '.adapters.agent.speech_settings')
    data = {}
    monkeypatch.setattr(module, 'QgsSettings', lambda: SimpleNamespace(
        value=lambda key, default=None: data.get(key, default), setValue=data.__setitem__))
    monkeypatch.setattr(module, 'delete_own_key', MagicMock(return_value=True))
    monkeypatch.setattr(module, 'load_settings', lambda: SimpleNamespace(
        target='https://filtermate.cloud', has_key=True, authcfg='chat-authcfg'))
    return module, data


@pytest.mark.parametrize('service', ['system', 'whisper', 'cloud', 'local'])
def test_a_choice_is_saved_and_read_back_without_any_key(settings, service):
    module, data = settings
    values = module.SpeechSettings(service=service, language='fr')
    saved = module.save_speech_settings(replace(values, accepted_target=values.target))
    assert module.load_speech_settings() == saved and saved.configured
    assert set(json.loads(data[module.KEY])) == {'service', 'base_url', 'model', 'language', 'device',
                                                 'accepted_target'}


@pytest.mark.parametrize('service', ['openai', 'mistral'])
def test_a_personal_key_service_of_an_earlier_version_is_no_choice_and_its_key_is_deleted(settings, service):
    module, data = settings
    data[module.KEY] = json.dumps({'service': service, 'accepted_target': 'https://api.example/v1',
                                   'authcfg': 'speech-authcfg', 'key_target': 'https://api.example/v1',
                                   'use_provider_key': False})
    values = module.load_speech_settings()
    assert values == module.SpeechSettings() and not values.configured
    module.delete_own_key.assert_called_once_with('speech-authcfg')
    assert json.loads(data[module.KEY]) == {}  # forgotten once: the next start has nothing to delete
    module.load_speech_settings()
    module.delete_own_key.assert_called_once()


def test_the_key_of_the_chat_is_never_deleted_by_the_dictation(settings):
    module, data = settings
    data[module.KEY] = json.dumps({'service': 'openai', 'authcfg': 'chat-authcfg', 'use_provider_key': True})
    assert not module.load_speech_settings().configured
    module.delete_own_key.assert_not_called()


def test_a_locked_key_store_is_tried_again_at_the_next_reading(settings, monkeypatch):
    module, data = settings
    monkeypatch.setattr(module, 'delete_own_key', MagicMock(side_effect=module.KeyStoreError('locked')))
    data[module.KEY] = json.dumps({'service': 'mistral', 'authcfg': 'speech-authcfg'})
    assert not module.load_speech_settings().configured
    assert json.loads(data[module.KEY])['authcfg'] == 'speech-authcfg'  # kept, to delete it once the store opens


def test_a_kept_choice_of_an_earlier_version_loses_its_key_fields_only(settings):
    module, data = settings
    data[module.KEY] = json.dumps({'service': 'whisper', 'accepted_target': 'whisper:base', 'language': 'fr',
                                   'authcfg': '', 'key_target': '', 'use_provider_key': False})
    values = module.load_speech_settings()
    assert values.service == 'whisper' and values.configured and values.language == 'fr'
    assert 'authcfg' not in json.loads(data[module.KEY])
    module.delete_own_key.assert_not_called()


def test_unreadable_preferences_are_no_choice(settings):
    module, data = settings
    for raw in ('not json', '[]', json.dumps({'service': 'local', 'base_url': 'https://remote.example/v1'})):
        data[module.KEY] = raw
        assert not module.load_speech_settings().configured


def test_the_cloud_is_reached_only_with_the_session_of_the_agent(settings, monkeypatch):
    module, _data = settings
    signed = SimpleNamespace(target='https://api.filtermate.cloud', has_key=True, authcfg='cloud-authcfg')
    monkeypatch.setattr(module, 'load_settings', lambda: signed)
    account = types.ModuleType('fm_speech_settings_test.adapters.agent.cloud_account')
    account.access_token_source = lambda values: (lambda: 'token-of-' + values.authcfg)
    monkeypatch.setitem(sys.modules, 'fm_speech_settings_test.adapters.agent.cloud_account', account)
    origin, token = module.cloud_account()
    assert origin == 'https://api.filtermate.cloud' and token() == 'token-of-cloud-authcfg'
    assert module.cloud_signed_in()
    monkeypatch.setattr(module, 'load_settings', lambda: replace_ns(signed, has_key=False))
    with pytest.raises(ValueError, match='Sign in to FilterMate Cloud'):
        module.cloud_account()
    assert not module.cloud_signed_in()


@pytest.fixture
def service(settings, monkeypatch):
    """The public document of the service: ``answer`` is the reply to it, ``asked`` what was asked, in order."""
    module, _data = settings
    asked = []
    http = types.ModuleType('fm_speech_settings_test.adapters.agent.bounded_http')
    http.HttpFailure = type('HttpFailure', (Exception,), {})
    http.fetch_later = None

    def fetch(url, max_bytes=0, timeout_ms=0):
        asked.append(url)
        assert 0 < max_bytes and 0 < timeout_ms <= 10_000
        if isinstance(state.answer, Exception):
            raise state.answer
        return SimpleNamespace(status=state.answer[0], content=state.answer[1])
    http.fetch = fetch
    monkeypatch.setitem(sys.modules, http.__name__, http)
    monkeypatch.setattr(module, 'cloud_account',
                        lambda: ('https://api.filtermate.cloud', lambda: asked.append('token')))
    state = SimpleNamespace(module=module, asked=asked, answer=(200, b'{}'), failure=http.HttpFailure)
    return state


@pytest.mark.parametrize('document, takes', [(b'{"speech": true}', True), (b'{"speech": false}', False), (b'{}', True)])
def test_the_service_says_if_it_takes_dictation_once_the_session_is_renewed(service, document, takes):
    service.answer = (200, document)
    assert service.module.cloud_takes_dictation() is takes
    assert service.asked == ['token', 'https://api.filtermate.cloud/.well-known/filtermate-agent']


@pytest.mark.parametrize('answer', [(503, b'{"speech": true}'), (200, b'<html>'), (200, b'[]'), None])
def test_a_service_that_does_not_answer_is_said_before_recording(service, answer):
    service.answer = answer or service.failure('the server took too long to answer')
    with pytest.raises(ValueError, match='could not be reached'):
        service.module.cloud_takes_dictation()


def test_a_session_that_is_over_ends_the_question(service, monkeypatch):
    def ended():
        raise ValueError('Your Cloud session expired. Sign in again.')
    monkeypatch.setattr(service.module, 'cloud_account', lambda: ('https://api.filtermate.cloud', ended))
    with pytest.raises(ValueError, match='session expired'):
        service.module.cloud_takes_dictation()
    assert service.asked == []


def replace_ns(namespace, **changes):
    return SimpleNamespace(**{**vars(namespace), **changes})
