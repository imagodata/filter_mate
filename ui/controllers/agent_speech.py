# -*- coding: utf-8 -*-
"""Microphone capture -> transcription -> editable draft. It never submits an agent request.

Before any choice the microphone takes the first way there is (core/agent/speech.py): the dictation of the system,
else Whisper on this computer, else FilterMate Cloud; the settings open only for what needs a yes (installing Whisper,
sending the recording to FilterMate Cloud).
"""
import sys
import time
import uuid
from dataclasses import replace
from functools import partial

from qgis.PyQt.QtCore import QCoreApplication, QObject, QTimer
from qgis.PyQt.QtWidgets import QDialog

from ...adapters.agent.speech_settings import cloud_signed_in, cloud_takes_dictation, load_speech_settings
from ...core.agent.speech import (CLOUD, LOCAL, MAX_SECONDS, SYSTEM, WHISPER, cloud_transcription_request,
                                  default_service, system_dictation_hint, transcription_request, validate_settings)


def _tr(text):
    return QCoreApplication.translate('AgentSpeech', text)


class AgentSpeechController(QObject):
    def __init__(self, host, capture_factory=None, request_factory=None):
        super().__init__(host.panel)
        self.host = host
        self._capture_factory, self._request_factory = capture_factory, request_factory
        self._capture = self._request = None
        self._settings = None
        self._opens = ''  # the identifier of the request the recording under way opens (AgentPanel.draft_request)
        self._generation = 0
        self._closed = False
        self._started = None
        self._timer = QTimer(self)
        self._timer.setInterval(500)
        self._timer.timeout.connect(self._tick)
        host.panel.destroyed.connect(self.close)

    def settings(self):
        self.cancel()
        from ..widgets.agent_speech import SpeechSettingsDialog
        values = load_speech_settings()
        if not values.configured:
            values = replace(values, service=self._default_service(), base_url='', model='')
        dialog = SpeechSettingsDialog(values, self.host.panel)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                if dialog.chosen.service == SYSTEM:
                    self._system_dictation()
                else:
                    self.host.panel.set_status(_tr('Microphone configured. Click the microphone to dictate.'))
                return True
        finally:
            dialog.deleteLater()
        return False

    @staticmethod
    def _default_service():
        from ...adapters.agent.speech_whisper import installed
        return default_service(sys.platform, installed(), cloud_signed_in())

    def _system_dictation(self):
        self.host.panel.input.setFocus()
        self.host.panel.set_status(_tr(system_dictation_hint(sys.platform)))

    def toggle(self):
        if self._closed:
            return
        if self.host.panel._speech_state == 'recording':
            self.transcribe()
            return
        if self.host.panel._speech_state == 'transcribing':
            self.cancel()
            return
        values = load_speech_settings()
        if not values.configured:
            if self._default_service() == SYSTEM:  # the system's dictation needs no yes: it is the first way
                self._system_dictation()
            else:
                self.settings()
            return
        if values.service == SYSTEM:
            self._system_dictation()
            return
        if values.service == WHISPER:
            from ...adapters.agent.speech_whisper import installed
            if not installed():
                self.settings()
                return
        try:
            validate_settings(values)
            if values.service == CLOUD and not cloud_signed_in():  # said before recording, not after
                raise ValueError('Sign in to FilterMate Cloud in the agent settings to have your dictation transcribed.')
            self._generation += 1
            generation = self._generation
            self._settings = values
            if values.service == CLOUD and not self._cloud_ready(generation):
                return
            if self._capture_factory is None:
                from ...adapters.agent.speech_audio import AudioCapture
                factory = AudioCapture
            else:
                factory = self._capture_factory
            self._capture = factory(lambda: self._listening(generation),
                lambda error: self._fail(error) if generation == self._generation else None,
                lambda: self.transcribe() if generation == self._generation else None, self)
            self.host.panel.set_speech_state('recording', _tr('Requesting microphone access…'), can_transcribe=False)
            self._capture.start(values.device)
        except (ValueError, RuntimeError, ImportError) as exc:
            self._fail(str(exc))

    def _cloud_ready(self, generation):
        """Whether to record for FilterMate Cloud: the session is renewed and the service asked first, so that a refusal
        comes before the user speaks. False once cancelled meanwhile: nothing to say, nor to stop in what started since."""
        self.host.panel.set_speech_state('recording', _tr('Connecting to FilterMate Cloud…'), can_transcribe=False)
        refusal = None
        try:
            if not cloud_takes_dictation():
                refusal = _not_offered()
        except (ValueError, RuntimeError) as exc:
            refusal = str(exc)
        if self._closed or generation != self._generation:
            return False
        if refusal:
            raise ValueError(refusal)
        return True

    def _listening(self, generation):
        if self._closed or generation != self._generation:
            return
        self._started = time.monotonic()
        self._timer.start()
        self._tick()

    def _tick(self):
        if self._started is None or self._settings is None:
            return
        seconds = int(time.monotonic() - self._started)
        if seconds >= MAX_SECONDS:
            self.transcribe()
            return
        label = {LOCAL: _tr('Local service'), WHISPER: _tr('Whisper on this computer'),
                 CLOUD: 'FilterMate Cloud'}[self._settings.service]
        self.host.panel.set_speech_state('recording', _tr('Recording… {} · {}').format(
            f'{seconds // 60}:{seconds % 60:02} / {MAX_SECONDS // 60}:{MAX_SECONDS % 60:02}', label))

    def transcribe(self):
        if self._capture is None or self._closed:
            return
        self._timer.stop()
        self._started = None
        capture, self._capture = self._capture, None
        generation = self._generation
        try:
            wav = capture.stop()
            capture.deleteLater()
            if self._closed or generation != self._generation:
                return
            self.host.panel.set_speech_state('transcribing', _tr('Transcribing…'))
            self._opens = ''  # only a dictation of FilterMate Cloud opens a request: never the one of a draft sent since
            if self._settings.service == WHISPER:
                from ...adapters.agent.speech_whisper import WhisperJob
                self._request = WhisperJob(lambda text, error: self._done(generation, text, error), self,
                                           wav=wav, language=self._settings.language)
                return
            describe = None
            if self._settings.service == CLOUD:
                from ...adapters.agent.speech_settings import cloud_account
                origin, token = cloud_account()
                # Counted with the request this draft becomes, dictated in one go or in several
                self._opens = self.host.panel.draft_request or str(uuid.uuid4())
                bearer = token()  # the session may be renewed first, in an event loop
                if self._closed or generation != self._generation:  # cancelled meanwhile
                    return
                build = partial(cloud_transcription_request, origin, wav, language=self._settings.language,
                                opens=self._opens)
                request, describe, renewed = build(bearer), cloud_refusal, lambda: build(token(bearer))
            else:
                request = transcription_request(self._settings, wav)
            if self._request_factory is None:
                from ...adapters.agent.speech_transport import SpeechRequest
                factory = SpeechRequest
            else:
                factory = self._request_factory
            done = lambda text, error: self._done(generation, text, error)  # noqa: E731
            self._request = (factory(request, done, self, describe=describe, renewed=renewed) if describe is not None
                             else factory(request, done, self))
        except (ValueError, RuntimeError, ImportError) as exc:
            capture.cancel()
            capture.deleteLater()
            if generation == self._generation:  # else cancelled meanwhile: nothing to say, nor to stop in one started since
                self._fail(str(exc))

    def _done(self, generation, text, error):
        if self._closed or generation != self._generation:
            return
        self._request = None
        self._settings = None
        self.host.panel.set_speech_state('idle')
        if error:
            self._fail(error)
        elif text:
            self.host.panel.insert_draft_text(text)
            if self._opens:
                self.host.panel.draft_request = self._opens
            self.host.panel.set_status(_tr('Dictation added to the draft. Review it, then press Send.'))

    def _fail(self, error):
        if self._closed:
            return
        self.cancel()
        self.host.panel.set_status(_tr('Microphone: {}').format(_tr(error)), error=True)

    def cancel(self, update=True):
        self._generation += 1
        self._timer.stop()
        self._started = None
        capture, request = self._capture, self._request
        self._capture = self._request = None
        self._settings = None
        if capture is not None:
            capture.cancel()
            capture.deleteLater()
        if request is not None:
            request.abort()
        if update and not self._closed:
            self.host.panel.set_speech_state('idle')

    def close(self, *_):
        self._closed = True
        self.cancel(update=False)


def _not_offered():
    return _tr('FilterMate Cloud does not transcribe dictation yet. Use the dictation of your system or Whisper '
               'on this computer (Microphone settings).')


def cloud_refusal(error):
    """What FilterMate Cloud's refusal of a dictation says, in the words of the agent's (its account, its plan, its
    month: ui/controllers/agent_error_texts.py). A service without the route, or without a provider for speech, offers
    the two other ways."""
    code = error.code or error.message
    if error.status == 404 or code == 'speech_not_configured':
        return _not_offered()
    if code in ('invalid_audio', 'invalid_language'):
        return _tr('FilterMate Cloud could not read this recording. Dictate it again, or check the language in the '
                   'Microphone settings.')
    from ...adapters.agent.settings import (
        account_first_payment, account_state, load_settings, offers_are_full, sales_are_closed,
    )
    from .agent_error_texts import error_words
    values = load_settings()
    words = error_words(error, sales_closed=sales_are_closed(values.target), subscription=account_state(values),
                        offers_full=offers_are_full(values.target), first_payment=account_first_payment(values))
    return ' '.join(part for part in (words.title, words.advice) if part)
