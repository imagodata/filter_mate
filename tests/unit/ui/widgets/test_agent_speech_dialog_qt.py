# -*- coding: utf-8 -*-
"""The microphone settings on real Qt widgets (PyQt5, offscreen): three ways in the order of the first one there is
(the system, Whisper on this computer, FilterMate Cloud), the local server as an advanced choice, and no key any more
(decided on 23/12/2026). FilterMate Cloud takes the recording only with an explicit yes.
"""
import importlib
import os
import pathlib
import sys
import types
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

QtWidgets = pytest.importorskip("PyQt5.QtWidgets")
from PyQt5 import QtCore, QtGui  # noqa: E402

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_agent_speech_dialog_test"


def _load():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    qt = {"qgis.PyQt": types.ModuleType("qgis.PyQt"), "qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui,
          "qgis.PyQt.QtWidgets": QtWidgets, "qgis.PyQt.QtNetwork": MagicMock()}
    saved = {name: sys.modules.get(name) for name in qt}
    sys.modules.update(qt)  # for the imports only: the modules loaded keep the real Qt classes
    try:
        for name, path in (("", _ROOT), (".core", _ROOT / "core"), (".core.agent", _ROOT / "core" / "agent"),
                           (".adapters", _ROOT / "adapters"), (".adapters.agent", _ROOT / "adapters" / "agent"),
                           (".ui", _ROOT / "ui"), (".ui.widgets", _ROOT / "ui" / "widgets")):
            package = types.ModuleType(_PKG + name)
            package.__path__ = [str(path)]
            sys.modules[_PKG + name] = package
        importlib.import_module(f"{_PKG}.adapters.agent.speech_whisper")
        importlib.import_module(f"{_PKG}.ui.controllers.agent_speech")
        importlib.import_module(f"{_PKG}.ui.controllers.agent_error_texts")  # the words of a refusal of the Cloud
        return app, importlib.import_module(f"{_PKG}.ui.widgets.agent_speech")
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


_APP, speech = _load()


def _dialog(values, signed_in=True):
    return speech.SpeechSettingsDialog(values, saver=MagicMock(), signed_in=lambda: signed_in)


def test_the_ways_come_in_the_order_of_the_first_one_there_is_and_no_key_is_asked():
    dialog = _dialog(speech.SpeechSettings())
    assert [dialog.service.itemData(row) for row in range(dialog.service.count())] == [
        'system', 'whisper', 'cloud', 'local']
    assert not hasattr(dialog, 'key') and not hasattr(dialog, 'reuse_key')
    dialog.done(0)


def test_the_cloud_takes_the_recording_only_with_a_yes():
    dialog = _dialog(speech.SpeechSettings())
    dialog.service.setCurrentIndex(dialog.service.findData('cloud'))
    assert not dialog.consent.isHidden() and not dialog.consent.isChecked()
    assert dialog.address.isHidden() and dialog.model.isHidden()
    assert 'units' in dialog.note.text() and 'Sign in' not in dialog.note.text()
    dialog.accept()
    dialog._saver.assert_not_called()
    assert 'FilterMate Cloud' in dialog.error.text()
    dialog.consent.setChecked(True)
    dialog.accept()
    values = dialog._saver.call_args.args[0]
    assert values.service == 'cloud' and values.configured and not values.base_url and not values.model


def test_the_cloud_says_to_sign_in_first_when_the_agent_is_not_on_it():
    dialog = _dialog(speech.SpeechSettings(service='cloud'), signed_in=False)
    assert 'Sign in to FilterMate Cloud' in dialog.note.text()
    dialog.done(0)


def test_a_yes_given_to_the_cloud_is_kept_when_the_settings_open_again():
    dialog = _dialog(speech.SpeechSettings(service='cloud', accepted_target='cloud'))
    assert dialog.consent.isChecked() and dialog.values().configured
    dialog.done(0)


def test_the_local_server_keeps_its_address_and_model_and_others_never_save_them():
    dialog = _dialog(speech.SpeechSettings(service='local', base_url='http://localhost:8000/v1'))
    assert not dialog.address.isHidden() and dialog.address.text() == 'http://localhost:8000/v1'
    dialog.service.setCurrentIndex(dialog.service.findData('whisper'))
    values = dialog.values()
    assert values.base_url == '' and values.model == ''
    dialog.done(0)


def test_system_dictation_hides_server_and_recording_controls_and_saves_without_an_api_key():
    dialog = _dialog(speech.SpeechSettings(service='system'))
    for widget in (dialog.address, dialog.model, dialog.consent, dialog.device, dialog.language,
                   dialog.test_microphone, dialog.test_transcription, dialog.install_whisper):
        assert widget.isHidden()
    assert not dialog.service.isHidden() and 'dictation' in dialog.note.text().lower()
    dialog.accept()
    values = dialog._saver.call_args.args[0]
    assert values.service == 'system' and values.configured


def test_selecting_whisper_or_declining_installation_never_downloads(monkeypatch):
    module = importlib.import_module(speech.__package__.replace('.ui.widgets', '.adapters.agent') + '.speech_whisper')
    install = MagicMock()
    monkeypatch.setattr(module, 'WhisperJob', install)
    monkeypatch.setattr(module, 'installed', lambda: False)
    monkeypatch.setattr(speech.QMessageBox, 'question', lambda *_args: speech.QMessageBox.StandardButton.No)
    dialog = _dialog(speech.SpeechSettings())
    dialog.service.setCurrentIndex(dialog.service.findData('whisper'))
    assert dialog.address.isHidden() and not dialog.install_whisper.isHidden()
    install.assert_not_called()
    dialog.install_whisper.click()
    install.assert_not_called()
    dialog.accept()
    dialog._saver.assert_not_called()
    assert 'Install Whisper' in dialog.error.text()
    dialog.done(0)


def test_installation_requires_yes_and_closing_the_dialog_cancels_the_download(monkeypatch):
    module = importlib.import_module(speech.__package__.replace('.ui.widgets', '.adapters.agent') + '.speech_whisper')
    install = MagicMock()
    monkeypatch.setattr(module, 'WhisperJob', install)
    monkeypatch.setattr(speech.QMessageBox, 'question', lambda *_args: speech.QMessageBox.StandardButton.Yes)
    dialog = _dialog(speech.SpeechSettings(service='whisper'))
    dialog.install_whisper.click()
    install.assert_called_once()
    assert install.call_args.kwargs == {'prepare': True}
    assert not dialog.service.isEnabled() and dialog._install_job is install.return_value
    dialog.accept()
    dialog._saver.assert_not_called()
    dialog.done(0)
    install.return_value.abort.assert_called_once()


@pytest.mark.parametrize('service', ['system', 'whisper', 'cloud', 'local'])
def test_guided_modes_keep_visible_form_fields_readable_and_save_accessible(service):
    dialog = _dialog(speech.SpeechSettings(service=service))
    dialog.show()
    _APP.processEvents()
    for widget in (dialog.service, dialog.device, dialog.language, dialog.address, dialog.model, dialog.consent):
        if not widget.isHidden():
            assert widget.height() >= widget.minimumSizeHint().height()
    assert dialog._buttons.isVisibleTo(dialog)
    assert dialog._buttons.geometry().bottom() <= dialog.height()
    dialog.done(0)


class _Capture:
    """A microphone that records at once."""
    level = 0.0

    def __init__(self, listening, *_):
        self._listening = listening

    def start(self, _device):
        self._listening()

    def stop(self):
        return b'RIFF\0\0\0\0WAVE' + bytes(100)

    def cancel(self):
        pass

    def deleteLater(self):
        pass


@pytest.fixture
def cloud(monkeypatch):
    """The dialog set on FilterMate Cloud with a yes; what the service answers, and what left for it."""
    service = types.SimpleNamespace(takes=True, asked=0, sent=[], renew=[], meanwhile=lambda: None, token=lambda: None)

    def takes():
        service.asked += 1
        service.meanwhile()
        if isinstance(service.takes, Exception):
            raise service.takes
        return service.takes

    def token(refused=''):
        service.token()
        return 'renewed' if refused == 'token' else 'token'

    settings = types.ModuleType(f'{_PKG}.adapters.agent.speech_settings')
    settings.cloud_takes_dictation = takes
    settings.cloud_account = lambda: ('https://cloud.example', token)
    monkeypatch.setitem(sys.modules, settings.__name__, settings)
    captures = []

    def capture(*args):
        captures.append(_Capture(*args))
        return captures[-1]

    dialog = speech.SpeechSettingsDialog(speech.SpeechSettings(service='cloud'), saver=MagicMock(), signed_in=lambda: True,
                                         capture_factory=capture,
                                         request_factory=lambda request, done, parent, renewed=None, **_:
                                         service.sent.append(request) or service.renew.append(renewed))
    dialog.consent.setChecked(True)
    service.dialog, service.captures = dialog, captures
    yield service
    dialog.done(0)


@pytest.mark.parametrize('answer, said', [
    (False, 'does not transcribe dictation yet'),
    (ValueError('FilterMate Cloud could not be reached. Check your connection, then try again.'), 'could not be reached')])
def test_a_test_of_the_transcription_asks_the_cloud_before_it_records(cloud, answer, said):
    """It recorded first: the refusal came after the user had spoken."""
    cloud.takes = answer
    cloud.dialog._toggle_test()
    assert cloud.asked == 1 and not cloud.captures
    assert said in cloud.dialog.test_status.text() and not cloud.dialog.test_transcription.isEnabled()
    assert cloud.dialog.test_microphone.text() == 'Test microphone'


def test_without_the_yes_the_microphone_is_tried_without_asking_anything(cloud):
    cloud.dialog.consent.setChecked(False)
    cloud.dialog._toggle_test()
    assert cloud.captures and cloud.asked == 0


def test_the_recording_is_sent_to_a_cloud_that_takes_it(cloud):
    cloud.dialog._toggle_test()
    cloud.dialog._stop_test()
    cloud.dialog._transcribe_test()
    assert cloud.asked == 2 and len(cloud.sent) == 1
    again = cloud.renew[0]()  # its session refused: the same recording, once more
    assert again.body == cloud.sent[0].body and again.headers['Authorization'] == 'Bearer renewed'


def test_a_recording_made_before_the_yes_is_not_sent_to_a_cloud_that_takes_none(cloud):
    cloud.dialog.consent.setChecked(False)
    cloud.dialog._toggle_test()
    cloud.dialog._stop_test()
    cloud.dialog.consent.setChecked(True)
    cloud.takes = False
    cloud.dialog._transcribe_test()
    assert cloud.asked == 1 and not cloud.sent and 'does not transcribe' in cloud.dialog.test_status.text()
    assert cloud.dialog.test_transcription.isEnabled()  # the recording is kept, for another service


@pytest.mark.parametrize('when', ['meanwhile', 'token'])
def test_a_test_cancelled_while_the_cloud_is_waited_for_sends_nothing(cloud, when):
    cloud.dialog._toggle_test()
    cloud.dialog._stop_test()
    setattr(cloud, when, cloud.dialog._toggle_test)  # « Cancel transcription », clicked during the wait
    cloud.dialog._transcribe_test()
    assert not cloud.sent and cloud.dialog.test_status.text() == 'Test cancelled.'


def test_unticked_while_the_cloud_is_asked_nothing_is_recorded(cloud):
    cloud.meanwhile = lambda: cloud.dialog.consent.setChecked(False)
    cloud.dialog._toggle_test()
    assert not cloud.captures
