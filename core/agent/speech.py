# -*- coding: utf-8 -*-
"""Bounded in-memory dictation: PCM conversion and the transcription wire formats.

Three ways to dictate, offered in this order (decided by Simon on 23/12/2026): the dictation of the system where there
is one (Windows, macOS), Whisper installed on this computer, and FilterMate Cloud, which has the recording transcribed
and counts it in the units of the account. An OpenAI-compatible server already running on this computer stays as an
advanced choice; nothing of it leaves the computer. Transcription with a personal key (OpenAI, Mistral) is gone: a
setting that named one is read as no choice at all.
"""
from __future__ import annotations

import io
import ipaddress
import json
import math
import re
import struct
import uuid
import wave
from dataclasses import dataclass
from urllib.parse import quote, urlsplit

from .providers.base import HttpRequest, check_base_url
from .request_kind import DICTATION

SAMPLE_RATE = 16000
MAX_SECONDS = 120
MAX_SAMPLES = SAMPLE_RATE * MAX_SECONDS
MAX_WAV_BYTES = MAX_SAMPLES * 2 + 44
MAX_RESPONSE_BYTES = 256 * 1024
SYSTEM, WHISPER, CLOUD, LOCAL = 'system', 'whisper', 'cloud', 'local'
SERVICES = {
    SYSTEM: ('system', ''),
    WHISPER: ('whisper:base', 'base'),
    CLOUD: ('cloud', ''),  # the address is the one of the account (the agent settings), the model the service's
    LOCAL: ('http://127.0.0.1:8000/v1', 'whisper-1'),
}
# Services of earlier versions, with a personal key: a setting that names one is no choice (its key is forgotten).
REMOVED = frozenset(('openai', 'mistral'))
# Where FilterMate Cloud takes a recording: the WAV itself, the language in the query.
CLOUD_ROUTE = '/v1/audio/transcriptions'
SYSTEM_PLATFORMS = ('win32', 'darwin')


def has_system_dictation(platform):
    """Whether the system offers a dictation of its own (Windows voice typing, the Dictation of macOS)."""
    return platform in SYSTEM_PLATFORMS


def default_service(platform, whisper_ready=False, cloud_ready=False):
    """The way to dictate before any choice: the system's where there is one, else Whisper when it is installed,
    else FilterMate Cloud when the account is signed in; Whisper, to install, when nothing is there yet."""
    if has_system_dictation(platform):
        return SYSTEM
    if whisper_ready:
        return WHISPER
    return CLOUD if cloud_ready else WHISPER


def system_dictation_hint(platform):
    """The system starts dictation; FilterMate focuses its draft and never simulates global keystrokes."""
    if platform == 'win32':
        return ('Click in the draft, then press Windows + H to dictate. Windows voice typing uses an online service; '
                'its microphone and privacy settings are managed by Windows.')
    if platform == 'darwin':
        return ('Enable Dictation in System Settings > Keyboard, then click in the draft and use your Dictation '
                'shortcut or microphone key. macOS indicates whether recognition runs on this Mac or uses a server.')
    return ('Use your desktop dictation tool in the draft if one is installed. There is no common system dictation '
            'shortcut on Linux. For dictation managed by FilterMate, choose Whisper on this computer.')


@dataclass(frozen=True)
class SpeechSettings:
    service: str = SYSTEM
    base_url: str = ''
    model: str = ''
    language: str = ''
    device: str = ''
    accepted_target: str = ''

    @property
    def target(self):
        return (self.base_url.strip() or SERVICES.get(self.service, SERVICES[SYSTEM])[0]).rstrip('/')

    @property
    def chosen_model(self):
        return self.model.strip() or SERVICES.get(self.service, SERVICES[SYSTEM])[1]

    @property
    def configured(self):
        return self.accepted_target == self.target


def _check_language(language):
    if language and not re.fullmatch(r'[a-z]{2,3}', language):
        raise ValueError('Language is an ISO code such as fr or en, or empty for automatic detection.')


def validate_settings(settings: SpeechSettings):
    if settings.service not in SERVICES:
        raise ValueError('Choose a transcription service.')
    _check_language(settings.language)
    if settings.service != LOCAL:
        if settings.base_url and settings.base_url != SERVICES[settings.service][0]:
            raise ValueError('This dictation mode does not use a service address.')
        if settings.service == WHISPER and settings.chosen_model != 'base':
            raise ValueError('The built-in Whisper engine uses the multilingual base model.')
        if settings.service in (SYSTEM, CLOUD) and settings.model:
            raise ValueError('This dictation mode does not use a transcription model.')
        return
    target = settings.target
    check_base_url(target, False)
    parts = urlsplit(target)
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError('Use a service address without credentials, query or fragment.')
    host = (parts.hostname or '').lower()
    try:
        local = host == 'localhost' or ipaddress.ip_address(host).is_loopback
    except ValueError:
        local = host == 'localhost'
    if not local:
        raise ValueError('The local transcription service must run on this computer (localhost).')
    if not settings.chosen_model or len(settings.chosen_model) > 200 or any(c in settings.chosen_model for c in '\r\n'):
        raise ValueError('Choose a transcription model (at most 200 characters).')


def _check_wav(wav):
    if not 44 < len(wav) <= MAX_WAV_BYTES or not wav.startswith(b'RIFF') or wav[8:12] != b'WAVE':
        raise ValueError('The recorded audio is empty or exceeds the dictation limit.')


def transcription_request(settings: SpeechSettings, wav: bytes) -> HttpRequest:
    """The POST of an OpenAI-compatible server on this computer: the audio, the model and the language."""
    validate_settings(settings)
    if settings.service != LOCAL:
        raise ValueError('This dictation mode does not send audio to a transcription service.')
    if not settings.configured:
        raise ValueError('Configure the microphone service before recording.')
    _check_wav(wav)
    boundary = 'filtermate-' + uuid.uuid4().hex
    parts = []
    fields = {'model': settings.chosen_model}
    if settings.language:
        fields['language'] = settings.language
    for name, value in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    parts.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="dictation.wav"\r\n'
                  'Content-Type: audio/wav\r\n\r\n'.encode(), wav, f'\r\n--{boundary}--\r\n'.encode()])
    headers = {'Content-Type': f'multipart/form-data; boundary={boundary}', 'Accept': 'application/json'}
    return HttpRequest(settings.target + '/audio/transcriptions', headers, b''.join(parts))


def cloud_transcription_request(origin: str, wav: bytes, token: str, language: str = '',
                                request_id: str = '', opens: str = '') -> HttpRequest:
    """The POST to FilterMate Cloud: the WAV as it is, the language in the query, the session of the account. The
    service picks its model and counts the recording in the units of the account; ``request_id`` keeps a transport
    retry from being counted twice. ``opens``: the identifier of the request of the user the dictated draft opens."""
    _check_language(language)
    _check_wav(wav)
    if not token or any(c in token for c in '\r\n'):
        raise ValueError('Sign in to FilterMate Cloud in the agent settings to have your dictation transcribed.')
    origin = (origin or '').strip().rstrip('/')
    check_base_url(origin, token)
    parts = urlsplit(origin)
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError('Use a service address without credentials, query or fragment.')
    url = origin + CLOUD_ROUTE + ('?language=' + quote(language) if language else '')
    headers = {'Content-Type': 'audio/wav', 'Accept': 'application/json', 'Authorization': 'Bearer ' + token,
               'X-Request-ID': request_id or str(uuid.uuid4())}
    if opens:
        headers.update({'X-Agent-Request': opens, 'X-Agent-Request-Kind': DICTATION})
    return HttpRequest(url, headers, wav)


def transcription_text(body: bytes) -> str:
    if len(body) > MAX_RESPONSE_BYTES:
        raise ValueError('The transcription response is too large.')
    try:
        data = json.loads(body)
    except (ValueError, UnicodeError, RecursionError):
        raise ValueError('The transcription service did not return a JSON transcript.') from None
    text = data.get('text') if isinstance(data, dict) else None
    if not isinstance(text, str) or not text.strip():
        raise ValueError('No speech was recognized. Try recording again.')
    if len(text) > 20000:
        raise ValueError('The transcript is too long for a dictation.')
    return text.strip()


class PcmBuffer:
    """Convert device PCM in small chunks to mono 16-bit/16 kHz, with a bounded recording duration.

    No audioop (removed in Python 3.13), external encoder, temporary file or model download is needed.
    Fractional resampling position and incomplete device frames survive chunk boundaries.
    """
    def __init__(self, rate: int, channels: int, sample_format: str, little_endian=True, max_samples=MAX_SAMPLES):
        codes = {'s16': ('h', 32768), 's32': ('i', 2147483648), 'u8': ('B', 128), 'f32': ('f', 1)}
        if sample_format not in codes or not 8000 <= rate <= 192000 or not 1 <= channels <= 8:
            raise ValueError('The microphone audio format is not supported.')
        code, self._scale = codes[sample_format]
        self._unsigned = sample_format == 'u8'
        self._frame = struct.Struct(('<' if little_endian else '>') + code * channels)
        self._rate, self._channels = rate, channels
        self._carry = b''
        self._pcm = bytearray()
        self._index, self._next, self._previous = 0, 0, None
        self._max = min(MAX_SAMPLES, max_samples)
        self.peak = 0
        self.level = 0.0

    @property
    def full(self):
        return len(self._pcm) // 2 >= self._max

    @property
    def seconds(self):
        return len(self._pcm) / (2 * SAMPLE_RATE)

    def feed(self, chunk: bytes):
        peak = 0
        chunk = self._carry + chunk
        end = len(chunk) - len(chunk) % self._frame.size
        self._carry = chunk[end:]
        for frame in self._frame.iter_unpack(chunk[:end]):
            if self.full:
                break
            value = sum(frame) / self._channels
            if self._unsigned:
                value -= 128
            value = value * 32768 / self._scale
            if not math.isfinite(value):
                value = 0
            if self._previous is None:
                self._previous = value
            while self._next <= self._index * SAMPLE_RATE and not self.full:
                fraction = (self._next - (self._index - 1) * SAMPLE_RATE) / SAMPLE_RATE
                interpolated = self._previous + min(1, max(0, fraction)) * (value - self._previous)
                sample = max(-32768, min(32767, round(interpolated)))
                self.peak = max(self.peak, abs(sample))
                peak = max(peak, abs(sample))
                self._pcm.extend(struct.pack('<h', sample))
                self._next += self._rate
            self._previous = value
            self._index += 1
        self.level = peak / 32768

    def wav(self):
        if self.seconds < 0.15 or not self.peak:
            raise ValueError('No audio was recorded. Check the microphone and try again.')
        output = io.BytesIO()
        with wave.open(output, 'wb') as stream:
            stream.setnchannels(1)
            stream.setsampwidth(2)
            stream.setframerate(SAMPLE_RATE)
            stream.writeframes(self._pcm)
        return output.getvalue()

    def clear(self):
        self._pcm.clear()
        self._carry = b''
        self.level = 0.0
