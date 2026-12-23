"""Dictation's data boundary: bounded PCM, no files, explicit destination, no automatic submission."""
import io
import struct
import wave
from dataclasses import replace

import pytest

from core.agent.speech import (PcmBuffer, SpeechSettings, cloud_transcription_request, default_service, transcription_request,
                               transcription_text, validate_settings)

pytestmark = pytest.mark.unit


def local(**kwargs):
    values = SpeechSettings(**kwargs)
    return replace(values, accepted_target=values.target)


@pytest.mark.parametrize('service', ['system', 'whisper'])
def test_system_and_managed_whisper_never_build_a_network_transcription_request(service):
    values = SpeechSettings(service=service)
    validate_settings(values)
    assert not values.configured
    values = replace(values, accepted_target=values.target)
    assert values.configured
    with pytest.raises(ValueError, match='does not send audio'):
        transcription_request(values, recorded())


def test_the_managed_whisper_model_and_destination_cannot_be_changed_into_download_urls():
    with pytest.raises(ValueError, match='multilingual base'):
        validate_settings(SpeechSettings(service='whisper', model='https://example.org/model'))
    with pytest.raises(ValueError, match='service address'):
        validate_settings(SpeechSettings(service='whisper', base_url='https://example.org'))


def recorded():
    buffer = PcmBuffer(16000, 1, 's16')
    buffer.feed(struct.pack('<h', 2000) * 4000)
    return buffer.wav()


def test_pcm_wav_and_incomplete_frames_are_independent_of_chunk_boundaries():
    raw = b''.join(struct.pack('<hh', index * 3, index) for index in range(10000))
    whole, chunks = PcmBuffer(44100, 2, 's16'), PcmBuffer(44100, 2, 's16')
    whole.feed(raw)
    for offset in range(0, len(raw), 173):
        chunks.feed(raw[offset:offset + 173])
    assert whole.wav() == chunks.wav()
    with wave.open(io.BytesIO(chunks.wav())) as stream:
        assert (stream.getnchannels(), stream.getsampwidth(), stream.getframerate()) == (1, 2, 16000)
        assert abs(stream.getnframes() - 10000 * 16000 / 44100) <= 1


@pytest.mark.parametrize('sample_format, data', [
    ('s16', struct.pack('<h', 1200)), ('s32', struct.pack('<i', 1200 * 65536)),
    ('f32', struct.pack('<f', 1200 / 32768)), ('u8', bytes([133]))])
def test_common_device_formats_are_normalized(sample_format, data):
    buffer = PcmBuffer(48000, 1, sample_format)
    buffer.feed(data * 10000)
    with wave.open(io.BytesIO(buffer.wav())) as stream:
        assert stream.getnframes() > 3000
        assert struct.unpack('<h', stream.readframes(1))[0] > 1000


def test_big_endian_and_duration_limit_are_bounded():
    buffer = PcmBuffer(16000, 1, 's16', little_endian=False, max_samples=2500)
    buffer.feed(struct.pack('>h', 4000) * 10000)
    assert buffer.full and buffer.seconds == 2500 / 16000
    with wave.open(io.BytesIO(buffer.wav())) as stream:
        assert stream.getnframes() == 2500
        assert struct.unpack('<h', stream.readframes(1))[0] == 4000
    buffer.clear()
    assert buffer.seconds == 0


def test_silence_and_short_recordings_are_never_submitted():
    for data in (b'', b'\0\0' * 4000, struct.pack('<h', 2000) * 10):
        buffer = PcmBuffer(16000, 1, 's16')
        buffer.feed(data)
        with pytest.raises(ValueError, match='No audio'):
            buffer.wav()


def test_live_level_drops_with_silence_without_losing_the_recording_peak():
    buffer = PcmBuffer(16000, 1, 's16')
    buffer.feed(struct.pack('<h', 16384) * 4000)
    assert buffer.level == 0.5
    buffer.feed(b'\0\0' * 4000)
    assert buffer.level == 0
    assert len(buffer.wav()) > 44
    buffer.clear()
    assert buffer.level == 0


def test_local_multipart_contains_only_audio_model_and_language():
    request = transcription_request(local(service='local', language='fr'), recorded())
    assert request.url == 'http://127.0.0.1:8000/v1/audio/transcriptions'
    assert 'Authorization' not in request.headers
    assert b'name="file"; filename="dictation.wav"' in request.body and b'RIFF' in request.body
    assert b'name="model"\r\n\r\nwhisper-1' in request.body
    assert b'name="language"\r\n\r\nfr' in request.body
    assert 'RIFF' not in repr(request)


def test_cloud_sends_the_wav_itself_with_the_session_and_never_a_model():
    request = cloud_transcription_request('https://api.filtermate.cloud', recorded(), 'session-token', 'fr', 'rid-1')
    assert request.url == 'https://api.filtermate.cloud/v1/audio/transcriptions?language=fr'
    assert request.body.startswith(b'RIFF') and request.headers['Content-Type'] == 'audio/wav'
    assert request.headers['Authorization'] == 'Bearer session-token' and request.headers['X-Request-ID'] == 'rid-1'
    assert 'session-token' not in repr(request) and b'model' not in request.body
    automatic = cloud_transcription_request('https://api.filtermate.cloud/', recorded(), 'session-token')
    assert automatic.url == 'https://api.filtermate.cloud/v1/audio/transcriptions'
    assert automatic.headers['X-Request-ID']  # a fresh one: a transport retry of it is not counted twice


@pytest.mark.parametrize('origin, token, language, message', [
    ('https://api.filtermate.cloud', '', '', 'Sign in'),
    ('https://api.filtermate.cloud', 'bad\r\ntoken', '', 'Sign in'),
    ('http://cloud.example', 'session-token', '', 'https'),
    ('https://user:pass@cloud.example', 'session-token', '', 'credentials'),
    ('https://api.filtermate.cloud', 'session-token', 'fr-FR', 'ISO code'),
])
def test_cloud_refuses_what_would_leak_the_session_or_a_bad_language(origin, token, language, message):
    with pytest.raises(ValueError, match=message):
        cloud_transcription_request(origin, recorded(), token, language)


def test_cloud_refuses_an_empty_or_oversized_recording():
    for wav in (b'', b'RIFF' + b'\0' * 40, b'NOPE' + b'\0' * 100):
        with pytest.raises(ValueError, match='empty or exceeds'):
            cloud_transcription_request('https://api.filtermate.cloud', wav, 'session-token')


def test_cloud_and_system_need_no_address_nor_model():
    for service in ('cloud', 'system'):
        validate_settings(SpeechSettings(service=service, language='fr'))
        with pytest.raises(ValueError, match='service address'):
            validate_settings(SpeechSettings(service=service, base_url='https://example.org'))
        with pytest.raises(ValueError, match='transcription model'):
            validate_settings(SpeechSettings(service=service, model='whisper-1'))
    values = SpeechSettings(service='cloud')
    assert values.target == 'cloud' and not values.configured
    with pytest.raises(ValueError, match='does not send audio'):
        transcription_request(replace(values, accepted_target='cloud'), recorded())


@pytest.mark.parametrize('platform, whisper, cloud, expected', [
    ('win32', False, False, 'system'), ('darwin', True, True, 'system'),
    ('linux', True, True, 'whisper'), ('linux', False, True, 'cloud'), ('linux', False, False, 'whisper'),
])
def test_the_first_way_there_is_the_system_then_whisper_then_the_cloud(platform, whisper, cloud, expected):
    assert default_service(platform, whisper, cloud) == expected


@pytest.mark.parametrize('service', ['openai', 'mistral', 'unknown'])
def test_a_personal_key_service_is_no_choice_any_more(service):
    with pytest.raises(ValueError, match='Choose a transcription service'):
        validate_settings(SpeechSettings(service=service))


def test_local_wire_format_has_the_model_and_the_language_only():
    settings = local(service='local', model='custom-whisper', language='fr')
    request = transcription_request(settings, recorded())
    assert request.url == settings.target + '/audio/transcriptions'
    assert b'name="model"\r\n\r\ncustom-whisper\r\n' in request.body
    assert b'name="language"\r\n\r\nfr\r\n' in request.body and b'languages[]' not in request.body
    assert 'Authorization' not in request.headers
    request = transcription_request(local(service='local'), recorded())
    assert b'name="language"' not in request.body


@pytest.mark.parametrize('values', [
    SpeechSettings(service='local', base_url='http://remote.example/v1'),
    SpeechSettings(service='local', base_url='file:///tmp/audio'),
    SpeechSettings(service='local', base_url='http://user:pass@localhost/v1'),
    SpeechSettings(service='local', base_url='http://localhost/v1?token=x'),
    SpeechSettings(service='local', base_url='https://remote.example/v1'), SpeechSettings(language='fr-FR'),
    SpeechSettings(service='local', model='bad\r\nname'), SpeechSettings(service='unknown')])
def test_invalid_targets_and_fields_are_refused(values):
    with pytest.raises(ValueError):
        validate_settings(values)


def test_transcript_is_plain_text_and_response_is_bounded():
    assert transcription_text(b'{"text":"  <layer> filtre  ","extra":42}') == '<layer> filtre'
    for body in (b'not json', b'{"text":" "}', b'{"text":false}', b'[]', b'{' * 300000):
        with pytest.raises(ValueError):
            transcription_text(body)
