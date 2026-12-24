# -*- coding: utf-8 -*-
"""« Common settings » with the real settings and the real manager of the configuration (review of 24/12/2026): a language
chosen from « As QGIS », the one shown already, AGENT switched off. test_common_settings_qt.py has the group alone."""
import copy
import importlib
import json
import sys
import types

import pytest

from .test_common_settings_qt import _APP, _PKG, _QT, _ROOT, DEFAULT, QtCore, QtWidgets, common, model, presets, wizard

pytestmark = pytest.mark.unit
Role = QtCore.Qt.ItemDataRole


def settled():
    for _turn in range(8):
        _APP.processEvents()


@pytest.fixture
def dock(monkeypatch, tmp_path):
    """The configuration of a dock, its tree and its manager; QGIS is in French."""
    for name, module in _QT.items():
        monkeypatch.setitem(sys.modules, name, module)
    for suffix in (".config", ".ui.managers", ".infrastructure.utils", ".adapters.qgis"):
        package = types.ModuleType(_PKG + suffix)
        package.__path__ = [str(_ROOT.joinpath(*suffix.strip(".").split(".")))] if suffix != ".config" else []
        monkeypatch.setitem(sys.modules, package.__name__, package)
    data, path = copy.deepcopy(DEFAULT), tmp_path / "config.json"
    config = types.ModuleType(_PKG + ".config.config")
    config.ENV_VARS = {"CONFIG_DATA": data, "CONFIG_JSON_PATH": str(path)}
    monkeypatch.setitem(sys.modules, config.__name__, config)
    manager = importlib.import_module(_PKG + ".ui.managers.config_model_manager")
    settings = importlib.import_module(_PKG + ".adapters.agent.plugin_settings")
    monkeypatch.setattr(settings, "_applier", None)  # AGENT is off: no conversation gave its tools the panel
    plugin = types.SimpleNamespace(_current_locale="fr", shown=[])

    def reload_translator(locale):
        plugin.shown.append(locale)
        plugin._current_locale = "fr" if locale == "auto" else locale
    plugin.reload_translator = reload_translator
    utils = types.ModuleType("qgis.utils")
    utils.plugins = {importlib.import_module(_PKG + ".core.domain.plugin_package").PLUGIN_PACKAGE: plugin}
    monkeypatch.setitem(sys.modules, "qgis.utils", utils)
    kept = {}
    monkeypatch.setattr(common, "QSettings", lambda: types.SimpleNamespace(
        value=lambda key, default=None: kept.get(key, default), setValue=kept.__setitem__))
    monkeypatch.setattr(common.CommonSettings, "_layout_now", lambda self: (presets.CLASSIC, True))
    refused = []
    monkeypatch.setattr(common.CommonSettings, "_refused", lambda self, text: refused.append(text))
    made = types.SimpleNamespace(
        CONFIG_DATA=data, widgets_initialized=True, plugin_dir=str(tmp_path), _controller_integration=None, refused=refused,
        _fm_sections=types.SimpleNamespace(_pages={"exploring": None, "agent": None}), plugin=plugin, path=path)
    made._config_model_manager = manager.ConfigModelManager(made)

    def saved(item):
        """What ConfigController does of a change: every setting read again from the tree, but the language."""
        if item.model().itemFromIndex(item.index().siblingAtColumn(0)).data(Role.DisplayRole) != "LANGUAGE":
            fresh = made.config_model.serialize()
            data.clear()
            data.update(fresh)
    made._controller_integration = types.SimpleNamespace(delegate_config_data_changed=saved)
    made.data_changed_configuration_model = made._config_model_manager.data_changed_configuration_model

    def tree(language):
        data["APP"]["DOCKWIDGET"]["LANGUAGE"]["value"] = language
        made.config_model = model.JsonModel(data=data, editable_values=True)
        made._config_model_manager.connect_config_model_signal()
    made.tree = tree
    tree("auto")
    window = QtWidgets.QWidget()
    window.resize(327, 500)
    made.card = common.install(made, QtWidgets.QVBoxLayout(window))
    window.show()
    settled()
    yield made
    window.close()
    window.deleteLater()


def language(dock):
    """What the configuration holds, what is on the disk, and what the group shows."""
    of = lambda data: data["APP"]["DOCKWIDGET"]["LANGUAGE"]["value"]  # noqa: E731
    return of(dock.CONFIG_DATA), of(json.loads(dock.path.read_text())), dock.card.fields["language"].currentData()


def choose(dock, key, value):
    field = dock.card.fields[key]
    field.setCurrentIndex(field.findData(value))
    field.activated.emit(field.currentIndex())
    settled()


@pytest.mark.parametrize("start, wanted, shown", [
    ("auto", "de", "de"), ("auto", "fr", "fr"), ("fr", "auto", "fr"), ("fr", "de", "de"), ("de", "fr", "fr")])
def test_a_language_is_kept_from_any_other(dock, start, wanted, shown):
    """From « As QGIS » none was: the text of the row is set first, and that first change still said « auto »."""
    dock.tree(start)
    dock.card.sync()
    choose(dock, "language", wanted)
    assert language(dock) == (wanted, wanted, wanted) and dock.plugin._current_locale == shown and dock.refused == []


def test_the_editor_of_the_tree_keeps_it_too_and_the_last_of_two_choices_wins(dock):
    datatypes = importlib.import_module(_PKG + ".ui.widgets.json_view.datatypes")
    item = dock._config_model_manager._value_item(dock.config_model, wizard.LANGUAGE.split("."))
    choices = item.data(Role.UserRole)["choices"]
    editor = QtWidgets.QComboBox()
    editor.addItems(choices)
    for code in ("de", "it"):
        editor.setCurrentIndex(choices.index(code))
        datatypes.ChoicesType().setModelData(editor, dock.config_model, item.index())
    settled()
    assert language(dock) == ("it", "it", "it") and dock.plugin.shown == ["it"]
    editor.setCurrentIndex(choices.index("de"))
    datatypes.ChoicesType().setModelData(editor, dock.config_model, item.index())
    editor.setCurrentIndex(choices.index("it"))
    datatypes.ChoicesType().setModelData(editor, dock.config_model, item.index())
    settled()
    assert language(dock) == ("it", "it", "it") and dock.plugin.shown == ["it"]  # back to it: nothing was done
    choose(dock, "language", "es")
    assert language(dock) == ("es", "es", "es")  # and the next one is taken


def test_without_agent_a_choice_is_applied(dock):
    """The panel was the one AGENT gives its tools: there is none while it is off, and everything was refused."""
    box = dock.card.boxes["agent"]
    assert box.isChecked() and not dock.card.later.isVisible()
    box.click()
    settled()
    enabled = lambda: dock.CONFIG_DATA["APP"]["OPTIONS"]["AGENT"]["enabled"]["value"]  # noqa: E731
    assert dock.refused == [] and enabled() is False and not box.isChecked(), (dock.refused, enabled())
    assert dock.card.later.isVisible() and "restart" in dock.card.later.text()  # it is in the dock until then
    dock._fm_sections._pages.pop("agent")  # QGIS restarted
    dock.card.sync()
    assert not dock.card.later.isVisible()
    box.click()
    settled()
    assert enabled() is True and dock.card.later.isVisible()


def test_a_panel_that_is_not_ready_says_that_nothing_changed(dock):
    dock.widgets_initialized = False
    choose(dock, "theme", "dark")
    assert dock.refused and dock.card.fields["theme"].currentData() == "auto"
    dock.widgets_initialized, dock._config_model_manager = True, None
    choose(dock, "theme", "dark")
    assert len(dock.refused) == 2


def test_a_change_that_fails_gives_the_language_back(dock, monkeypatch):
    """All or none: the language asked with it was applied at the next tick, and the tree said the one of before."""
    manager = dock._config_model_manager
    for name in ("_realign_layer_kinds", "_realign_target_options", "_realign_sections"):
        monkeypatch.setattr(manager, name, lambda *_args: None)
    with pytest.raises(RuntimeError):
        manager.apply_settings({wizard.LANGUAGE: "de", "APP.DOCKWIDGET.NOT_THERE.AT_ALL": 1})
    settled()
    assert language(dock) == ("auto", "auto", "auto") and dock.plugin.shown == []
    choose(dock, "language", "es")
    assert language(dock) == ("es", "es", "es")


def test_a_configuration_without_a_language_shows_the_one_chosen(dock):
    del dock.CONFIG_DATA["APP"]["DOCKWIDGET"]["LANGUAGE"]
    dock.config_model = model.JsonModel(data=dock.CONFIG_DATA, editable_values=True)
    dock._config_model_manager.connect_config_model_signal()
    dock._config_model_manager.apply_settings({wizard.LANGUAGE: "de"})
    settled()
    assert language(dock) == ("de", "de", "de") and dock.plugin.shown == ["de"]
