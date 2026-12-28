# -*- coding: utf-8 -*-
"""The Model tab of the agent settings, on real Qt widgets (Qt5/Qt6, offscreen): the models of FilterMate Cloud, the
address, the consent that holds for one address.

Loaded under a private package with ``qgis.PyQt`` pointing at the installed binding for the import only (the root conftest mocks Qt
for the other tests), and ``qgis.core`` mocked: no request leaves. Skipped without Qt.
"""
import importlib
import os
import pathlib
import sys
import types
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

try:
    from PyQt6 import QtCore, QtGui, QtWidgets
except ImportError:
    QtWidgets = pytest.importorskip("PyQt5.QtWidgets")
    from PyQt5 import QtCore, QtGui

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_PKG = "fm_agent_model_tab_test"
CLOUD = "https://filtermate.cloud"
ELSEWHERE = "https://cloud.example.org"


def _load():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    qt = {"qgis.PyQt": types.ModuleType("qgis.PyQt"), "qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui,
          "qgis.PyQt.QtWidgets": QtWidgets, "qgis.PyQt.QtNetwork": MagicMock(), "qgis.PyQt.QtXml": MagicMock()}
    if "qgis.core" not in sys.modules:
        qt["qgis.core"] = MagicMock()
    saved = {name: sys.modules.get(name) for name in qt}
    sys.modules.update(qt)  # for the imports only: the modules loaded keep the real Qt classes
    try:
        for name, path in (("", _ROOT), (".core", _ROOT / "core"), (".core.agent", _ROOT / "core" / "agent"),
                           (".adapters", _ROOT / "adapters"), (".adapters.agent", _ROOT / "adapters" / "agent"),
                           (".ui", _ROOT / "ui"), (".ui.widgets", _ROOT / "ui" / "widgets"),
                           (".ui.styles", _ROOT / "ui" / "styles")):
            package = types.ModuleType(_PKG + name)
            package.__path__ = [str(path)]
            sys.modules[_PKG + name] = package
        # imported by the dialog when it is built, after the stubs are gone: load it while they stand
        importlib.import_module(f"{_PKG}.adapters.agent.cloud_account")
        return (app, importlib.import_module(f"{_PKG}.ui.widgets.agent_panel"),
                importlib.import_module(f"{_PKG}.adapters.agent.settings"))
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


_APP, panel_module, settings_module = _load()
AgentSettingsDialog = panel_module.AgentSettingsDialog


def _dialog(**values):
    return AgentSettingsDialog(settings_module.AgentSettings(**values), settings_module.target_of, None)


def _models(dialog):
    return [dialog.model.itemText(index) for index in range(dialog.model.count())]


def test_the_first_tab_is_the_model_and_the_link_of_the_agent_opens_it():
    """show_settings_link names it "provider", a word of its schema."""
    dialog = _dialog()
    assert dialog.tabs.tabText(0) == "Model" and dialog._tab_pages["provider"] is dialog.tabs.widget(0)
    dialog.select_tab("sources")
    dialog.select_tab("provider")
    assert dialog.tabs.currentIndex() == 0


def test_nothing_of_the_dialog_offers_another_provider():
    dialog = _dialog(model="claude-haiku-5-5")
    texts = [widget.text() for kind in (QtWidgets.QLabel, QtWidgets.QAbstractButton) for widget in dialog.findChildren(kind)]
    texts += [widget.toolTip() for widget in dialog.findChildren(QtWidgets.QWidget)]
    texts += [combo.itemText(row) for combo in dialog.findChildren(QtWidgets.QComboBox) for row in range(combo.count())]
    texts += [field.placeholderText() for field in dialog.findChildren(QtWidgets.QLineEdit)]
    said = "\n".join(texts).lower()
    # « its own AI provider » is said of the applications that use the MCP server
    assert "provider" not in said.replace("its own ai provider", "")
    assert not any(word in said for word in ("ollama", "openai", "mistral", "api key"))


def test_the_models_of_the_service_are_proposed_and_another_can_be_typed():
    dialog = _dialog()
    assert _models(dialog) == ["claude-haiku-5-5", "claude-sonnet-5-6"]
    assert dialog.chosen_model() == "claude-haiku-5-5"  # a profile without a model starts with the first
    dialog.model.setEditText("  claude-opus-5-5 ")
    assert dialog.chosen_model() == "claude-opus-5-5"
    assert _dialog(model="claude-opus-5-5").chosen_model() == "claude-opus-5-5"


def test_the_models_proposed_are_those_of_the_account(monkeypatch):
    """The one written stays, whatever the account has: a name of before that the service still takes, or a typed one."""
    said = {}
    monkeypatch.setattr(settings_module, "cloud_ref", lambda origin: "ref1" if origin == CLOUD else "")
    monkeypatch.setattr(settings_module, "_announced", lambda origin: said)
    dialog = _dialog(model="claude-sonnet-5-5")
    nothing_known = ["claude-haiku-5-5", "claude-sonnet-5-6", "claude-sonnet-5-5"]
    assert _models(dialog) == nothing_known
    said["account"] = {"ref": "ref1", "models": ["claude-haiku-5-5"]}
    dialog.cloud_account.account_read.emit()  # read by its page, in the next tab
    assert _models(dialog) == ["claude-haiku-5-5", "claude-sonnet-5-5"] and dialog.chosen_model() == "claude-sonnet-5-5"
    assert _models(_dialog()) == ["claude-haiku-5-5"]
    dialog.base_url.setText(ELSEWHERE)  # no account there
    assert _models(dialog) == nothing_known and dialog.chosen_model() == "claude-sonnet-5-5"


def test_haiku_optimization_is_opt_in_and_available_only_for_its_model():
    dialog = _dialog(model="claude-haiku-5-5")
    assert dialog.haiku_optimized.isEnabled() and not dialog.haiku_optimized.isChecked()
    dialog.haiku_optimized.setChecked(True)
    dialog.model.setEditText("claude-sonnet-5-5")
    assert not dialog.haiku_optimized.isEnabled()
    dialog.model.setEditText("claude-haiku-5-5")
    assert dialog.haiku_optimized.isEnabled() and dialog.haiku_optimized.isChecked()


def test_the_address_is_the_one_of_the_service_unless_another_is_typed():
    dialog = _dialog()
    assert dialog.base_url.text() == "" and dialog.base_url.placeholderText() == CLOUD
    assert dialog.chosen_target() == CLOUD
    dialog.base_url.setText(ELSEWHERE + "/")
    assert dialog.chosen_target() == ELSEWHERE


def test_the_consent_holds_for_the_address_it_was_given_for():
    dialog = _dialog(model="claude-haiku-5-5", consent=True, consent_target=CLOUD)
    assert dialog.consent.isChecked()
    dialog.base_url.setText(ELSEWHERE)
    assert not dialog.consent.isChecked()  # asked again
    dialog.base_url.setText("")
    assert dialog.consent.isChecked()


def test_a_consent_given_to_another_provider_is_not_given_to_the_cloud():
    dialog = _dialog(consent=True, consent_target="https://api.openai.com/v1")
    assert not dialog.consent.isChecked()


def test_the_dialog_closes_at_once():
    dialog = _dialog()
    dialog.show()
    dialog.reject()
    assert not dialog.isVisible()


def test_what_leaves_is_shown_whole_and_its_box_stays_in_sight_on_a_small_screen():
    """Each text was cut to its first line: Qt opened the dialog before it knew how many lines they take."""
    dialog = _dialog()
    dialog.show()
    leaving = dialog.findChildren(QtWidgets.QLabel, "label_agent_settings_leaving")
    assert [label.text() for label in leaving] == list(panel_module.leaving_texts())
    for height in (0, 480):
        if height:
            dialog.resize(dialog.width(), height)
        for _ in range(20):
            _APP.processEvents()
        assert [label.text()[:30] for label in leaving if label.height() < label.heightForWidth(label.width())] == []
        box = QtCore.QRect(dialog.consent.mapTo(dialog, QtCore.QPoint(0, 0)), dialog.consent.size())
        assert dialog.rect().contains(box)
    dialog.close()
    dialog.deleteLater()


def test_automatic_is_proposed_when_the_account_says_the_service_can_choose(monkeypatch):
    said = {"account": {"ref": "ref1", "models": ["claude-haiku-5-5", "claude-sonnet-5-6"]}}
    monkeypatch.setattr(settings_module, "cloud_ref", lambda origin: "ref1" if origin == CLOUD else "")
    monkeypatch.setattr(settings_module, "_announced", lambda origin: said)
    today = _dialog(model="claude-sonnet-5-6", model_auto=True)  # the service of today: nothing changes
    assert _models(today) == ["claude-haiku-5-5", "claude-sonnet-5-6"]
    assert today.chosen_model() == "claude-sonnet-5-6" and today.chosen_automatic()  # what was saved stays
    said["account"]["model_by_request"] = True
    dialog = _dialog(model="claude-sonnet-5-6")
    assert _models(dialog) == ["Automatic", "claude-haiku-5-5", "claude-sonnet-5-6"]
    assert dialog.chosen_model() == "claude-sonnet-5-6" and not dialog.chosen_automatic()
    dialog.model.setCurrentIndex(0)
    assert dialog.chosen_model() == "claude-sonnet-5-6" and dialog.chosen_automatic()
    dialog.model.setEditText("claude-haiku-5-5")
    assert (dialog.chosen_model(), dialog.chosen_automatic()) == ("claude-haiku-5-5", False)
    saved = _dialog(model="claude-sonnet-5-6", model_auto=True)
    assert saved.model.currentText() == "Automatic" and saved.chosen_model() == "claude-sonnet-5-6"
    saved.base_url.setText(ELSEWHERE)  # no account there: the name is shown
    assert saved.chosen_model() == "claude-sonnet-5-6" and "Automatic" not in _models(saved)


def _offering(monkeypatch, offered=True):
    """What the account of CLOUD last said; another address has no account."""
    monkeypatch.setattr(settings_module, "offers_automatic",
                        lambda values: offered and values.base_url == CLOUD)


@pytest.mark.parametrize("typed", ["auto", "AUTOMATIC", " Automatic "])
def test_automatic_typed_is_the_choice_and_never_a_model(monkeypatch, typed):
    _offering(monkeypatch)
    dialog = _dialog(base_url=CLOUD, model="claude-haiku-5-5")
    dialog._fill_models()
    dialog.model.setEditText(typed)
    assert (dialog.chosen_automatic(), dialog.chosen_model()) == (True, "claude-haiku-5-5")


def test_automatic_typed_where_it_is_not_offered_is_not_sent_as_a_model(monkeypatch):
    _offering(monkeypatch, offered=False)
    dialog = _dialog(base_url=CLOUD, model="claude-haiku-5-5")
    dialog.model.setEditText("auto")
    assert (dialog.chosen_automatic(), dialog.chosen_model()) == (False, "claude-haiku-5-5")


def test_a_model_picked_where_automatic_is_not_offered_takes_the_choice_back(monkeypatch):
    _offering(monkeypatch, offered=False)
    dialog = _dialog(base_url=CLOUD, model="claude-haiku-5-5", model_auto=True)
    dialog._fill_models()
    assert dialog.chosen_automatic() is True  # nothing was touched
    dialog.model.setEditText("claude-sonnet-5-6")
    assert dialog.chosen_automatic() is False


def test_automatic_chosen_is_not_lost_by_another_address_and_back(monkeypatch):
    _offering(monkeypatch)
    dialog = _dialog(base_url=CLOUD, model="claude-haiku-5-5")
    dialog._fill_models()
    dialog.model.setEditText("Automatic")
    dialog.base_url.setText(ELSEWHERE)
    dialog.base_url.setText(CLOUD)
    assert dialog.chosen_automatic() is True and dialog.model.currentText() == "Automatic"
