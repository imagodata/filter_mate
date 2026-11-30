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
