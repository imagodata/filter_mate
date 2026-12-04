# -*- coding: utf-8 -*-
"""Optional Whisper installation and transcription in a private, cancellable Python process.

Packages live in a separate profile folder and are never added to QGIS' sys.path. Installation is started only
after the microphone dialog obtains consent. Once prepared, transcription uses local files only.
"""
from pathlib import Path
import sys

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QObject, QProcess, QTimer, pyqtSignal

from ...core.agent.speech import MAX_RESPONSE_BYTES, MAX_WAV_BYTES, transcription_text
from ._whisper_worker import PACKAGES, ready


def directory():
    return Path(QgsApplication.qgisSettingsDirPath()) / 'filtermate' / 'speech' / f'py{sys.version_info.major}{sys.version_info.minor}'


def installed():
    return ready(directory())


class WhisperJob(QObject):
    """``callback(text, error)`` on completion; abort suppresses the callback and kills the owned process."""

    progress_changed = pyqtSignal(str)

    def __init__(self, callback, parent=None, *, prepare=False, wav=b'', language='', folder=None, python=None):
        super().__init__(parent)
        self._callback, self._over = callback, False
        self._folder = Path(folder) if folder is not None else directory()
        if python is None:
            from ..qgis.coverage_layers.sam_model import python_executable
            python = python_executable()
        self._python = python
        self._stage = 'pip' if prepare else 'transcribe'
        self._wav, self._language = wav, language
        self._out, self._err = bytearray(), bytearray()
        self._process = QProcess(self)
        self._process.readyReadStandardOutput.connect(self._read_out)
        self._process.readyReadStandardError.connect(self._read_err)
        self._process.errorOccurred.connect(self._process_error)
        self._process.finished.connect(self._finished)
        self._process.started.connect(self._send_audio)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(lambda: self._finish('', 'Whisper took too long. Try again or use system dictation.'))
        # Deferred so the caller can keep the job before an error or callback arrives.
        QTimer.singleShot(0, self._start)

    def _start(self):
        if self._over:
            return
        try:
            if self._stage == 'pip':
                self.progress_changed.emit('Installing the Whisper engine…')
                self._folder.mkdir(parents=True, exist_ok=True)
                marker = self._folder / 'ready'
                if marker.exists():
                    marker.unlink()
                arguments = ['-I', '-m', 'pip', '--isolated', 'install', '--index-url', 'https://pypi.org/simple',
                             '--target', str(self._folder / 'packages'), '--upgrade', '--only-binary=:all:',
                             '--no-input', '--disable-pip-version-check', '--no-warn-script-location', *PACKAGES]
            else:
                if self._stage == 'download':
                    self.progress_changed.emit('Downloading and checking the Whisper model…')
                if self._stage == 'transcribe' and not 44 < len(self._wav) <= MAX_WAV_BYTES:
                    raise ValueError('The recording is empty or too long.')
                worker = str(Path(__file__).with_name('_whisper_worker.py'))
                arguments = ['-I', '-S', worker, '--prepare' if self._stage == 'download' else '--transcribe',
                             str(self._folder), self._language]
            self._timer.start(900000 if self._stage in ('pip', 'download') else 180000)
            self._process.start(self._python, arguments)
        except (OSError, ValueError) as exc:
            self._finish('', str(exc))

    def _send_audio(self):
        if self._stage == 'transcribe' and not self._over:
            self._process.write(self._wav)
            self._process.closeWriteChannel()
            self._wav = b''

    def _read_out(self):
        chunk = bytes(self._process.readAllStandardOutput())
        if self._stage == 'pip':
            self._out = (self._out + chunk)[-4000:]
        elif len(self._out) + len(chunk) > MAX_RESPONSE_BYTES:
            self._finish('', 'The transcription response is too large.')
        else:
            self._out.extend(chunk)

    def _read_err(self):
        self._err = (self._err + bytes(self._process.readAllStandardError()))[-4000:]

    def _process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self._finish('', 'Could not start Python for Whisper. Use system dictation or configure a local server.')

    def _finished(self, code, _status):
        if self._over:
            return
        self._timer.stop()
        self._read_out()
        self._read_err()
        if self._over:
            return
        if code:
            # Avoid exposing environment/proxy credentials from pip's output in the interface.
            import logging
            logging.getLogger(__name__).debug('Whisper failed during %s (exit %s)', self._stage, code)
            error = ('Whisper could not finish. Check the connection and available disk space, or use system dictation.'
                     if self._stage != 'transcribe' else
                     'Whisper could not transcribe. Open Microphone settings to repair the installation.')
            if self._stage == 'transcribe':
                import json
                try:
                    message = json.loads(bytes(self._out)).get('error')
                except (ValueError, AttributeError):
                    message = None
                if message in ('No speech was recognized. Try recording again.', 'The recording is empty or too long.'):
                    error = message
            self._finish('', error)
        elif self._stage == 'pip':
            self._stage = 'download'
            self._out.clear()
            self._err.clear()
            self._start()
        else:
            try:
                text = transcription_text(bytes(self._out))
            except ValueError as exc:
                self._finish('', str(exc))
            else:
                self._finish(text, '')

    def _finish(self, text, error):
        if self._over:
            return
        self._over = True
        callback, self._callback = self._callback, None
        self._timer.stop()
        if self._process.state() != QProcess.ProcessState.NotRunning:
            self._process.kill()
            self._process.waitForFinished(1000)
        self._wav = b''
        self._out.clear()
        self._err.clear()
        self.deleteLater()
        if callback is not None:
            callback(text, error)

    def abort(self):
        self._callback = None
        self._finish('', '')
