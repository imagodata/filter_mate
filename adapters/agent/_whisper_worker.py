# -*- coding: utf-8 -*-
"""Private CPU worker: launched with Python -I -S, never imported into QGIS.

Only --prepare may download. Transcription reads a bounded WAV from stdin and writes JSON to stdout;
no HTTP listener, audio file, chat history or QGIS data is involved.
"""
import io
import json
import os
from pathlib import Path
import sys
import wave

PACKAGE = 'faster-whisper==1.2.1'
PACKAGES = (PACKAGE, 'av>=11,<19')  # PyAV 19 removed metadata_errors, still used by faster-whisper 1.2.1.
REPOSITORY = 'Systran/faster-whisper-base'
REVISION = 'ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66'  # pragma: allowlist secret — public model revision
STAMP = '\n'.join(PACKAGES) + '\n' + REVISION
MODEL_FILES = ('config.json', 'model.bin', 'tokenizer.json', 'vocabulary.txt')
MAX_AUDIO = 16000 * 120 * 2 + 44


def ready(folder):
    root = Path(folder)
    try:
        return ((root / 'ready').read_text(encoding='utf-8') == STAMP
                and (root / 'packages/faster_whisper/__init__.py').is_file()
                and all((root / 'model' / name).stat().st_size > 0 for name in MODEL_FILES))
    except OSError:
        return False


def main(argv):
    mode, folder = argv[:2]
    root = Path(folder)
    sys.path.insert(0, str(root / 'packages'))
    os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
    os.environ['HF_HUB_DISABLE_IMPLICIT_TOKEN'] = '1'  # nosec B105 - boolean environment flag to disable tokens
    # Plain HTTPS also works on networks that block the optional Xet/CAS transport.
    os.environ['HF_HUB_DISABLE_XET'] = '1'
    os.environ['HF_HOME'] = str(root / 'cache')
    if mode != '--prepare':
        os.environ['HF_HUB_OFFLINE'] = '1'
        if not ready(folder):
            raise ValueError('Whisper is not installed. Open Microphone settings to install or repair it.')
    from faster_whisper import WhisperModel
    if mode == '--prepare':
        from faster_whisper.utils import download_model
        download_model(REPOSITORY, output_dir=str(root / 'model'), revision=REVISION, use_auth_token=False)
    model = WhisperModel(str(root / 'model'), device='cpu', compute_type='int8',
                         cpu_threads=min(4, os.cpu_count() or 1), local_files_only=True)
    if mode == '--prepare':
        # Check the decoder as well as model loading before reporting an installation ready.
        from faster_whisper.audio import decode_audio
        sample = io.BytesIO()
        with wave.open(sample, 'wb') as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(16000)
            audio.writeframes(b'\0\0' * 1600)
        sample.seek(0)
        decode_audio(sample)
        (root / 'ready').write_text(STAMP, encoding='utf-8')
        return {'text': 'ready'}
    if mode != '--transcribe':
        raise ValueError('Unknown Whisper operation.')
    audio = sys.stdin.buffer.read(MAX_AUDIO + 1)
    if not 44 < len(audio) <= MAX_AUDIO or not audio.startswith(b'RIFF') or audio[8:12] != b'WAVE':
        raise ValueError('The recording is empty or too long.')
    language = argv[2] if len(argv) > 2 and argv[2] else None
    segments, _info = model.transcribe(io.BytesIO(audio), language=language, beam_size=3,
                                      vad_filter=True, condition_on_previous_text=False)
    text = ' '.join(segment.text.strip() for segment in segments).strip()
    if not text:
        raise ValueError('No speech was recognized. Try recording again.')
    if len(text) > 20000:
        raise ValueError('The transcript is too long for a dictation.')
    return {'text': text}


if __name__ == '__main__':
    try:
        result = main(sys.argv[1:])
    except Exception as exc:
        print(json.dumps({'error': str(exc)[:1500]}, ensure_ascii=True), flush=True)
        sys.exit(1)
    print(json.dumps(result, ensure_ascii=True), flush=True)
