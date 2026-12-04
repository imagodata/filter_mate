# -*- coding: utf-8 -*-
"""The API key of the microphone settings, on real Qt widgets (PyQt5, offscreen): a key typed stays when the address is
edited after it (audit of 2026-11-30, W12: pasting the key then adding /v1 to the address wiped it without a word);
the stored key, which belongs to its address, is no longer offered for another one.
"""
import importlib
import os
import pathlib
import sys
import types
from types import SimpleNamespace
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
        return app, importlib.import_module(f"{_PKG}.ui.widgets.agent_speech")
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


_APP, speech = _load()
_PROVIDER = SimpleNamespace(preset="anthropic", target="", has_key=False)


def _dialog(values):
    return speech.SpeechSettingsDialog(values, _PROVIDER, saver=MagicMock())


def test_a_key_typed_stays_when_the_address_is_edited_after_it():
    dialog = _dialog(speech.SpeechSettings(service="local", base_url="http://localhost:8000"))
    dialog.key.setText("typed-secret")
    dialog.address.setText("http://localhost:8000/v1")
    assert dialog.key.text() == "typed-secret"
    dialog.done(0)


def test_the_stored_key_is_offered_for_its_own_address_only():
    values = speech.SpeechSettings(service="openai")
    values = speech.replace(values, authcfg="stored", key_target=values.target)
    dialog = _dialog(values)
    assert dialog.key.placeholderText() == "Stored key"
    dialog.address.setText(values.target + "/other")
    assert dialog.key.placeholderText() == ""
    dialog.address.setText(values.target)  # back to its address: it is the key there again
    assert dialog.key.placeholderText() == "Stored key"
    dialog.done(0)


def test_a_new_service_still_starts_without_a_key():
    dialog = _dialog(speech.SpeechSettings(service="openai"))
    dialog.key.setText("openai-secret")
    dialog.service.setCurrentIndex(dialog.service.findData("mistral"))
    assert dialog.key.text() == ""
    dialog.done(0)


def test_system_dictation_hides_server_and_recording_controls_and_saves_without_an_api_key():
    dialog = _dialog(speech.SpeechSettings(service='system'))
    for widget in (dialog.address, dialog.model, dialog.key, dialog.device, dialog.language,
                   dialog.test_microphone, dialog.test_transcription, dialog.install_whisper):
        assert widget.isHidden()
    assert not dialog.service.isHidden() and 'dictation' in dialog.note.text().lower()
    dialog.accept()
    values = dialog._saver.call_args.args[0]
    assert values.service == 'system' and values.configured and not values.authcfg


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


@pytest.mark.parametrize('service', ['system', 'whisper', 'openai'])
def test_guided_modes_keep_visible_form_fields_readable_and_save_accessible(service):
    dialog = _dialog(speech.SpeechSettings(service=service))
    dialog.show()
    _APP.processEvents()
    for widget in (dialog.service, dialog.device, dialog.language, dialog.address, dialog.model, dialog.key):
        if not widget.isHidden():
            assert widget.height() >= widget.minimumSizeHint().height()
    assert dialog._buttons.isVisibleTo(dialog)
    assert dialog._buttons.geometry().bottom() <= dialog.height()
    dialog.done(0)
