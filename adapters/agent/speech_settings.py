# -*- coding: utf-8 -*-
"""Microphone preferences, independent of the chat.

No key of its own any more (decided on 23/12/2026): FilterMate Cloud transcribes with the session of the account the
agent signed in with. A setting of an earlier version that named OpenAI or Mistral is read as no choice, and the key
it had stored in the authentication database of QGIS is deleted the first time it is read.
"""
import json
import logging
from dataclasses import asdict, fields

from qgis.core import QgsSettings

from ...core.agent.speech import REMOVED, SpeechSettings, validate_settings
from .settings import KeyStoreError, delete_own_key, load_settings

KEY = 'filter_mate/agent/speech'
logger = logging.getLogger('FilterMate')

# Fields of earlier versions, read only to forget what they kept (a key of a transcription service).
_OLD_KEY_FIELDS = ('authcfg', 'key_target', 'use_provider_key')


def _forget_old_key(raw):
    """Delete the key an earlier version stored for transcription; False when there is one it could not delete."""
    authcfg = raw.get('authcfg')
    if not isinstance(authcfg, str) or not authcfg:
        return True
    try:
        if authcfg == load_settings().authcfg:
            return True  # the session of the account: never the dictation's to delete
        delete_own_key(authcfg)
        return True
    except KeyStoreError:
        logger.debug('The old transcription key could not be deleted yet', exc_info=True)
        return False


def load_speech_settings():
    try:
        raw = json.loads(str(QgsSettings().value(KEY, '{}') or '{}'))
        if not isinstance(raw, dict):
            return SpeechSettings()
        old = raw.get('service') in REMOVED or any(name in raw for name in _OLD_KEY_FIELDS)
        if old and _forget_old_key(raw):
            kept = {} if raw.get('service') in REMOVED else {
                name: value for name, value in raw.items() if name not in _OLD_KEY_FIELDS}
            QgsSettings().setValue(KEY, json.dumps(kept, ensure_ascii=False))
        if raw.get('service') in REMOVED:
            return SpeechSettings()
        names = {field.name for field in fields(SpeechSettings)}
        values = {name: value for name, value in raw.items() if name in names and isinstance(value, str)}
        result = SpeechSettings(**values)
        validate_settings(result)
        return result
    except (ValueError, TypeError, RecursionError):
        return SpeechSettings()


def save_speech_settings(values):
    validate_settings(values)
    QgsSettings().setValue(KEY, json.dumps(asdict(values), ensure_ascii=False))
    return values


def cloud_account():
    """The address of FilterMate Cloud and a source of fresh access tokens, from the session the agent signed in
    with.

    Raises:
        ValueError: FilterMate is not signed in: what to do, for the user.
    """
    values = load_settings()
    if not values.has_key:
        raise ValueError('Sign in to FilterMate Cloud in the agent settings to have your dictation transcribed.')
    from .cloud_account import access_token_source
    return values.target, access_token_source(values)


def cloud_takes_dictation():
    """Whether FilterMate Cloud can transcribe a recording made now: the session of the account is renewed if it
    ended, then the public document of the service says if it offers dictation. One that says nothing about it (an
    earlier service) says it in its answer to the recording.

    Raises:
        ValueError, KeyStoreError: Not signed in, the session is over, or the service cannot be reached; for the user.
    """
    from .bounded_http import HttpFailure, fetch
    from .cloud_usage_reader import DOCUMENT_ROUTE, MAX_BYTES, TIMEOUT_MS
    origin, token = cloud_account()
    token()
    try:
        reply = fetch(origin + DOCUMENT_ROUTE, max_bytes=MAX_BYTES, timeout_ms=TIMEOUT_MS)
        document = json.loads(reply.content) if reply.status == 200 else None
    except (HttpFailure, ValueError, RecursionError):
        document = None
    if not isinstance(document, dict):
        raise ValueError('FilterMate Cloud could not be reached. Check your connection, then try again.')
    return document.get('speech') is not False


def cloud_signed_in():
    """Whether FilterMate Cloud can transcribe now (the agent signed in to it), without reading any key."""
    try:
        return load_settings().has_key
    except Exception:  # the settings unreadable: no Cloud to offer
        return False
