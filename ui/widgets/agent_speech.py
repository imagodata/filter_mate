# -*- coding: utf-8 -*-
"""Microphone settings and an explicit, bounded recording/transcription test."""
from dataclasses import replace
from functools import partial
import time
import sys

from qgis.PyQt.QtCore import QCoreApplication, QTimer, Qt
from qgis.PyQt.QtGui import QGuiApplication
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
                                 QLabel, QLayout, QLineEdit, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                                 QScrollArea, QVBoxLayout, QWidget)

from ...core.agent.speech import (CLOUD, LOCAL, SERVICES, SYSTEM, WHISPER, SpeechSettings, cloud_transcription_request,
                                  system_dictation_hint, transcription_request, validate_settings)


def _tr(text):
    return QCoreApplication.translate('AgentSpeech', text)


class SpeechSettingsDialog(QDialog):
    def __init__(self, values, parent=None, saver=None, capture_factory=None, request_factory=None, signed_in=None):
        super().__init__(parent)
        self.setWindowTitle(_tr('Microphone settings'))
        self.setMinimumWidth(420)
        self._original, self._saver = values, saver
        # Whether FilterMate Cloud can transcribe now (the agent signed in to it): said in the note of its choice.
        if signed_in is None:
            from ...adapters.agent.speech_settings import cloud_signed_in
            signed_in = cloud_signed_in
        self._signed_in = signed_in
        self.chosen = None
        self._install_job = None
        self._capture_factory, self._request_factory = capture_factory, request_factory
        self._test_capture = self._test_request = None
        self._test_wav = b''
        self._test_started = None
        self._test_asking = False  # FilterMate Cloud is asked whether it transcribes: before the recording, or the sending
        self._test_generation = 0
        self._test_timer = QTimer(self)
        self._test_timer.setInterval(100)
        self._test_timer.timeout.connect(self._test_tick)
        self.service = QComboBox(self)
        self.service.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.service.setMinimumContentsLength(22)
        # In the order of the first way there is (core/agent/speech.py): the system, this computer, FilterMate Cloud.
        for key, label in ((SYSTEM, 'System dictation (no installation)'),
                           (WHISPER, 'Whisper on this computer (offline after installation)'),
                           (CLOUD, 'FilterMate Cloud (counted in your units)'),
                           (LOCAL, 'Existing local server (advanced)')):
            self.service.addItem(_tr(label), key)
        self.service.setCurrentIndex(max(0, self.service.findData(values.service)))
        self.address = QLineEdit(values.target, self)
        self.model = QLineEdit(values.chosen_model, self)
        self.language = QLineEdit(values.language, self)
        self.language.setPlaceholderText(_tr('Automatic, or a language code: fr, en…'))
        self.device = QComboBox(self)
        self.device.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.device.setMinimumContentsLength(22)
        self.device.addItem(_tr('System default microphone'), '')
        try:
            from ...adapters.agent.speech_audio import device_choices
            for key, label in device_choices():
                self.device.addItem(label, key)
        except (ImportError, RuntimeError):
            pass  # capture reports the missing component/device when the user tries to record
        if values.device and self.device.findData(values.device) < 0:
            self.device.addItem(_tr('Previously selected microphone (unavailable)'), values.device)
        self.device.setCurrentIndex(max(0, self.device.findData(values.device)))
        self.consent = QCheckBox(_tr('Send recorded audio to FilterMate Cloud for transcription'), self)
        self.note = QLabel(self)
        self.note.setWordWrap(True)
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.install_whisper = QPushButton(_tr('Install Whisper…'), self)
        self.install_whisper.clicked.connect(self._install_whisper)
        self.install_status = QLabel(self)
        self.install_status.setWordWrap(True)
        self.install_status.setTextFormat(Qt.TextFormat.PlainText)
        self.install_progress = QProgressBar(self)
        self.install_progress.setRange(0, 0)
        self.install_progress.hide()
        self.error = QLabel(self)
        self.error.setWordWrap(True)
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.test_microphone = QPushButton(_tr('Test microphone'), self)
        self.test_microphone.clicked.connect(self._toggle_test)
        self.test_transcription = QPushButton(_tr('Test transcription'), self)
        self.test_transcription.setEnabled(False)
        self.test_transcription.clicked.connect(self._transcribe_test)
        self.test_level = QProgressBar(self)
        self.test_level.setRange(0, 100)
        self.test_level.setValue(0)
        self.test_level.setFormat(_tr('Microphone level: %p%'))
        self.test_status = QLabel(_tr('Record up to 10 seconds, then test transcription with the settings above.'), self)
        self.test_status.setWordWrap(True)
        self.test_status.setTextFormat(Qt.TextFormat.PlainText)
        self.test_result = QPlainTextEdit(self)
        self.test_result.setReadOnly(True)
        self.test_result.setMaximumHeight(85)
        self.test_result.hide()
        form = QFormLayout()
        self._form = form
        for label, widget in (('Transcription service', self.service), ('Service address', self.address),
                              ('Transcription model', self.model), ('Language', self.language),
                              ('Microphone', self.device)):
            form.addRow(_tr(label), widget)
            widget.setMinimumHeight(widget.sizeHint().height())
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer = QVBoxLayout(self)
        self._body = QWidget(self)
        layout = QVBoxLayout(self._body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetMinAndMaxSize)
        intro = QLabel(_tr('Choose how to dictate. The recognized text stays in your draft until you send it.'), self)
        self._intro = intro
        intro.setWordWrap(True)
        layout.addWidget(intro)
        layout.addLayout(form)
        layout.addWidget(self.note)
        layout.addWidget(self.install_whisper)
        layout.addWidget(self.install_status)
        layout.addWidget(self.install_progress)
        layout.addWidget(self.consent)
        test_buttons = QHBoxLayout()
        test_buttons.addWidget(self.test_microphone)
        test_buttons.addWidget(self.test_transcription)
        layout.addLayout(test_buttons)
        layout.addWidget(self.test_level)
        layout.addWidget(self.test_status)
        layout.addWidget(self.test_result)
        layout.addWidget(self.error)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(self._body)
        outer.addWidget(scroll)
        outer.addWidget(buttons)
        self._buttons = buttons
        self.service.currentIndexChanged.connect(self._service_changed)
        self.address.textChanged.connect(self._destination_changed)
        self._destination_changed()
        for widget in (self.address, self.model, self.language):
            widget.textChanged.connect(self._test_settings_changed)
        self.consent.toggled.connect(self._test_settings_changed)

    def _test_settings_changed(self, *_):
        if self._test_request is not None or self._test_asking or not self.test_result.isHidden():
            self._reset_test(discard=False)
            self.test_result.clear()
            self.test_result.hide()
            self.test_status.setText(_tr('Settings changed. Test transcription again.'))

    def _reset_test(self, *, discard=True):
        self._test_generation += 1
        self._test_timer.stop()
        self._test_started = None
        self._test_asking = False
        capture, request = self._test_capture, self._test_request
        self._test_capture = self._test_request = None
        if capture is not None:
            capture.cancel()
            capture.deleteLater()
        if request is not None:
            request.abort()
        if discard:
            self._test_wav = b''
        self.device.setEnabled(True)
        self.test_level.setValue(0)
        self.test_microphone.setText(_tr('Test microphone'))
        self.test_transcription.setEnabled(bool(self._test_wav))

    def _test_error(self, generation, error):
        if generation != self._test_generation:
            return
        self._reset_test()
        self.test_status.setText(_tr(error))

    def _toggle_test(self):
        if self.service.currentData() == SYSTEM or self._install_job is not None:
            return
        if self._test_capture is not None:
            self._stop_test()
            return
        if self._test_request is not None or self._test_asking:
            self._reset_test()
            self.test_status.setText(_tr('Test cancelled.'))
            return
        self._reset_test()
        self.test_result.clear()
        self.test_result.hide()
        generation = self._test_generation
        try:
            # A recording to be sent to FilterMate Cloud: a refusal is said before the user speaks.
            if self.service.currentData() == CLOUD and self.consent.isChecked():
                if not self._cloud_takes_test(generation):
                    return
                self._cloud_answered()
            factory = self._capture_factory
            if factory is None:
                from ...adapters.agent.speech_audio import AudioCapture
                factory = partial(AudioCapture, max_seconds=10)
            self._test_capture = factory(lambda: self._test_listening(generation),
                lambda error: self._test_error(generation, error),
                lambda: self._stop_test() if generation == self._test_generation else None, self)
            self.device.setEnabled(False)
            self.test_microphone.setText(_tr('Stop microphone test'))
            self.test_status.setText(_tr('Requesting microphone access…'))
            self._test_capture.start(self.device.currentData() or '')
        except (ValueError, RuntimeError, ImportError) as exc:
            self._test_error(generation, str(exc))

    def _cloud_takes_test(self, generation):
        """As before a dictation (ui/controllers/agent_speech.py): the session is renewed, then the service says whether it
        transcribes. False once cancelled meanwhile; a refusal is raised. The test stays under way, to cancel, until
        ``_cloud_answered``."""
        from ...adapters.agent.speech_settings import cloud_takes_dictation
        from ..controllers.agent_speech import _not_offered
        self._test_asking = True
        self.test_transcription.setEnabled(False)
        self.test_microphone.setText(_tr('Cancel transcription'))
        self.test_status.setText(_tr('Connecting to FilterMate Cloud…'))
        offered = cloud_takes_dictation()
        if generation != self._test_generation:
            return False
        if not offered:
            raise ValueError(_not_offered())
        return True

    def _cloud_answered(self):
        self._test_asking = False
        self.test_microphone.setText(_tr('Test microphone'))

    def _test_listening(self, generation):
        if generation != self._test_generation:
            return
        self._test_started = time.monotonic()
        self._test_timer.start()
        self._test_tick()

    def _test_tick(self):
        if self._test_capture is None or self._test_started is None:
            return
        seconds = time.monotonic() - self._test_started
        if seconds >= 10:
            self._stop_test()
            return
        self.test_level.setValue(round(self._test_capture.level * 100))
        self.test_status.setText(_tr('Speak into the microphone… {} / 10 s').format(int(seconds)))

    def _stop_test(self):
        capture, self._test_capture = self._test_capture, None
        if capture is None:
            return
        generation = self._test_generation
        try:
            wav = capture.stop()
            if generation != self._test_generation:
                return
            self._test_wav = wav
            self._reset_test(discard=False)
            self.test_status.setText(_tr('Recording ready. Click Test transcription to check the service.'))
        except (ValueError, RuntimeError) as exc:
            capture.cancel()
            self._test_error(self._test_generation, str(exc))
        finally:
            capture.deleteLater()

    def _transcribe_test(self):
        if not self._test_wav or self._test_request is not None or self._test_asking:
            return
        generation = self._test_generation
        try:
            values = self.values()
            validate_settings(values)
            if not values.configured:
                raise ValueError('Choose whether to send recorded audio to FilterMate Cloud for transcription.')
            if values.service == WHISPER:
                from ...adapters.agent.speech_whisper import WhisperJob, installed
                if not installed():
                    raise ValueError('Install Whisper before testing transcription.')
                self._test_request = WhisperJob(lambda text, error: self._test_done(generation, text, error), self,
                                               wav=self._test_wav, language=values.language)
                self.test_transcription.setEnabled(False)
                self.test_microphone.setText(_tr('Cancel transcription'))
                self.test_status.setText(_tr('Transcribing…'))
                return
            # Test the unsaved form without writing settings.
            describe = None
            if values.service == CLOUD:
                from ...adapters.agent.speech_settings import cloud_account
                from ..controllers.agent_speech import cloud_refusal
                if not self._cloud_takes_test(generation):
                    return
                origin, token = cloud_account()
                bearer = token()  # the session may be renewed first, in an event loop
                if generation != self._test_generation:  # cancelled meanwhile: nothing is sent
                    return
                self._cloud_answered()
                build = partial(cloud_transcription_request, origin, self._test_wav, language=values.language)
                request, describe, renewed = build(bearer), cloud_refusal, lambda: build(token(bearer))
            else:
                request = transcription_request(values, self._test_wav)
            factory = self._request_factory
            if factory is None:
                from ...adapters.agent.speech_transport import SpeechRequest
                factory = SpeechRequest
            self.test_transcription.setEnabled(False)
            self.test_result.clear()
            self.test_result.hide()
            self.test_microphone.setText(_tr('Cancel transcription'))
            self.test_status.setText(_tr('Transcribing…'))
            done = lambda text, error: self._test_done(generation, text, error)  # noqa: E731
            self._test_request = (factory(request, done, self, describe=describe, renewed=renewed)
                                  if describe is not None else factory(request, done, self))
        except (ValueError, RuntimeError, ImportError) as exc:
            if generation != self._test_generation:  # cancelled meanwhile: nothing to say
                return
            # Keep the recording so the user can correct the settings and retry.
            self._reset_test(discard=False)
            self.test_status.setText(_tr(str(exc)))

    def _test_done(self, generation, text, error):
        if generation != self._test_generation:
            return
        self._test_request = None
        self._reset_test(discard=False)
        self.test_status.setText(_tr(error) if error else _tr('Transcription test succeeded.'))
        if not error:
            self.test_result.setPlainText(text)
            self.test_result.show()

    def _service_changed(self, *_):
        self._reset_test(discard=self.service.currentData() == SYSTEM)
        base, model = SERVICES[self.service.currentData()]
        self.address.setText(base)
        self.model.setText(model)
        self._destination_changed()

    def _destination_changed(self, *_):
        service = self.service.currentData()
        target = self.address.text().strip().rstrip('/')
        cloud = service == CLOUD
        managed = service != LOCAL
        for widget in (self.address, self.model):
            widget.setVisible(not managed)
            self._form.labelForField(widget).setVisible(not managed)
        for widget in (self.device, self.language):
            widget.setVisible(service != SYSTEM)
            self._form.labelForField(widget).setVisible(service != SYSTEM)
        for widget in (self.test_microphone, self.test_transcription, self.test_level, self.test_status):
            widget.setVisible(service != SYSTEM)
        self.install_whisper.setVisible(service == WHISPER)
        self.install_status.setVisible(service == WHISPER)
        self.consent.setVisible(cloud)
        self.consent.setChecked(self._original.accepted_target == target)
        if service == SYSTEM:
            note = _tr(system_dictation_hint(sys.platform))
        elif service == WHISPER:
            note = _tr('Whisper recognizes speech on this computer, without an API key or a server. '
                                 'Installation downloads the engine and a multilingual model (about 150 MB for the '
                                 'model, plus engine packages). No recorded audio is sent to a service.')
        else:
            note = (_tr('Audio stays in memory and is discarded after transcription. The text is inserted '
                             'in the draft; you review it and press Send yourself.') + '\n' +
            (_tr('Start your local OpenAI-compatible transcription server first. No audio leaves this computer.')
             if not cloud else _tr('FilterMate Cloud receives the recording, has it transcribed and counts it in the '
                                   'units of your account, as it counts the requests of the agent.')))
            if cloud and not self._signed_in():
                note += '\n' + _tr('Sign in to FilterMate Cloud in the agent settings first.')
        self.note.setText(note)
        self._fit_to_contents()

    def _fit_to_contents(self):
        """Keep the chosen mode readable on small screens; overflow scrolls above the fixed Save/Cancel row."""
        width = max(540, min(680, self.width()))
        content_width = width - 44  # margins and room for a scrollbar
        for label in (self._intro, self.note, self.test_status):
            label.setMinimumHeight(max(label.fontMetrics().height(), label.heightForWidth(content_width)))
        self._body.layout().activate()
        height = self._body.layout().sizeHint().height() + self._buttons.sizeHint().height() + 30
        screen = QGuiApplication.primaryScreen()
        maximum = screen.availableGeometry().height() - 60 if screen is not None else 760
        self.resize(width, min(height, maximum))

    def values(self):
        service = self.service.currentData()
        local = service == LOCAL  # the address and the model are the local server's only
        values = SpeechSettings(service=service, base_url=self.address.text().strip() if local else '',
            model=self.model.text().strip() if local else '', language=self.language.text().strip().lower(),
            device=self.device.currentData() or '')
        return replace(values, accepted_target=values.target if values.service != CLOUD
                       or self.consent.isChecked() else '')

    def _install_whisper(self):
        if self._install_job is not None:
            job, self._install_job = self._install_job, None
            job.abort()
            self._installation_done('', _tr('Installation cancelled.'))
            return
        question = _tr('Download and install Whisper for FilterMate?\n\n'
                       'The engine is downloaded from PyPI and the multilingual base model from Hugging Face '
                       '(about 150 MB for the model, plus engine packages). Files are kept in your QGIS profile, '
                       'separately from QGIS Python packages. After installation, recognition runs locally on the CPU '
                       'and no audio is uploaded. You can cancel the installation.')
        if QMessageBox.question(self, _tr('Install Whisper'), question,
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        from ...adapters.agent.speech_whisper import WhisperJob
        self._reset_test()
        self.install_whisper.setText(_tr('Cancel installation'))
        self.install_status.setText(_tr('Installing the engine and downloading the model…'))
        self.install_progress.show()
        self.service.setEnabled(False)
        self.test_microphone.setEnabled(False)
        self._install_job = WhisperJob(self._installation_done, self, prepare=True)
        self._install_job.progress_changed.connect(lambda message: self.install_status.setText(_tr(message)))

    def _installation_done(self, _text, error):
        self._install_job = None
        self.install_progress.hide()
        self.service.setEnabled(True)
        self.test_microphone.setEnabled(True)
        self.install_whisper.setText(_tr('Install or repair Whisper…'))
        self.install_status.setText(_tr(error) if error else _tr('Whisper is ready. Test the microphone, then save.'))

    def accept(self):
        if self._install_job is not None:
            self.error.setText(_tr('Wait for installation to finish, or cancel it first.'))
            return
        try:
            values = self.values()
            validate_settings(values)
            if values.service == WHISPER:
                from ...adapters.agent.speech_whisper import installed
                if not installed():
                    raise ValueError('Install Whisper before selecting this dictation mode.')
            if not values.configured:
                raise ValueError('Choose whether to send recorded audio to FilterMate Cloud for transcription.')
            if self._saver is None:
                from ...adapters.agent.speech_settings import save_speech_settings
                saver = save_speech_settings
            else:
                saver = self._saver
            self.chosen = saver(values)
        except (ValueError, RuntimeError) as exc:
            self.error.setText(_tr(str(exc)))
            return
        super().accept()

    def done(self, result):
        if self._install_job is not None:
            self._install_job.abort()
            self._install_job = None
        self._reset_test()
        self.test_result.clear()
        super().done(result)
