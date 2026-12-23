# -*- coding: utf-8 -*-
"""
The very first opening of FilterMate in a profile of QGIS shows no dialog (filter_mate.py, methods extracted with
ast: the module cannot be imported outside QGIS).

2026-12-23, audit of the interface: the first thing a new user saw was a modal « What's new in FilterMate », about
changes to a product they had never opened, and the AGENT section then showed a card « Set up FilterMate? » in front
of its welcome. What is new is for an update; the Discord invitation waits for the next opening, as before; the
setup starts from the link of the welcome, from the menu, or from the button of the dialog of what is new.
"""
import ast
import os
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

_PLUGIN = Path(__file__).resolve().parents[2] / "filter_mate.py"
_NAMES = ["_first_install", "_skip_whats_new", "run"]
_PKG = "fm_first_install_test"


class _Settings:
    """QSettings: one store for every instance."""

    values = {}

    def contains(self, key):
        return key in _Settings.values

    def value(self, key, default=None, type=None):  # noqa: A002 - Qt name
        return _Settings.values.get(key, default)

    def setValue(self, key, value):  # noqa: N802 - Qt name
        _Settings.values[key] = value


@pytest.fixture
def plugin(tmp_path, monkeypatch):
    """The plugin before its first run(), in a profile whose config.json is ``plugin.config`` (absent)."""
    tree = ast.parse(_PLUGIN.read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "FilterMate")
    methods = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in _NAMES]
    assert sorted(n.name for n in methods) == sorted(_NAMES)
    version = next(n.value.value for n in cls.body if isinstance(n, ast.Assign)
                   and getattr(n.targets[0], "id", "") == "WHATS_NEW_VERSION")
    config = tmp_path / "FilterMate" / "config.json"
    for name in (_PKG, _PKG + ".config"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setitem(sys.modules, _PKG + ".config.config",
                        types.SimpleNamespace(get_config_json_path=lambda: str(config)))
    _Settings.values = {}

    def app_class(_plugin_dir):
        """FilterMateApp: its run() writes the configuration, as init_env_vars() does."""
        def run():
            config.parent.mkdir(parents=True, exist_ok=True)
            config.write_text("{}", encoding="utf-8")
        return types.SimpleNamespace(run=run, dockwidget=MagicMock())

    namespace = {"logger": MagicMock(), "QSettings": _Settings, "os": os, "FilterMateApp": app_class,
                 "__package__": _PKG, "__name__": _PKG + ".filter_mate"}
    exec(compile(ast.Module(body=methods, type_ignores=[]), str(_PLUGIN), "exec"), namespace)
    plugin = types.SimpleNamespace(
        iface=MagicMock(), pluginIsActive=False, app=None, plugin_dir=str(tmp_path), tr=lambda message: message,
        WHATS_NEW_VERSION=version, config=config, onClosePlugin=MagicMock(),
        _show_whats_new=MagicMock(return_value=True), _show_discord_welcome=MagicMock(),
        _init_extensions_dockwidget_ui=MagicMock(), setup_with_agent=MagicMock())
    for name in _NAMES:
        setattr(plugin, name, types.MethodType(namespace[name], plugin))
    return plugin


@pytest.mark.unit
def test_a_first_install_opens_on_the_panel_without_a_dialog(plugin):
    plugin.run()
    plugin._show_whats_new.assert_not_called()
    plugin._show_discord_welcome.assert_not_called()
    plugin.setup_with_agent.assert_not_called()  # the welcome of AGENT has its link: nothing starts by itself
    plugin.app.dockwidget.install_agent_panel.assert_called_once_with(plugin)
    plugin.iface.messageBar().pushCritical.assert_not_called()
    # What changed up to this version is kept as seen: the dialog comes with the next update only.
    assert _Settings.values == {"FilterMate/whats_new_seen": plugin.WHATS_NEW_VERSION}


@pytest.mark.unit
def test_the_discord_invitation_waits_for_the_next_opening(plugin):
    plugin.run()
    plugin.app, plugin.pluginIsActive = None, False  # QGIS started again
    plugin._show_whats_new.return_value = False  # seen, as the real one answers once the version is recorded
    plugin.run()
    plugin._show_whats_new.assert_called_once_with()
    plugin._show_discord_welcome.assert_called_once_with()


@pytest.mark.unit
def test_an_update_still_says_what_is_new(plugin):
    """A profile that had FilterMate: its configuration is there, whatever the dialogs it has seen."""
    plugin.config.parent.mkdir(parents=True)
    plugin.config.write_text("{}", encoding="utf-8")
    assert plugin._first_install() is False
    plugin.run()
    plugin._show_whats_new.assert_called_once_with()
    plugin._show_discord_welcome.assert_not_called()  # one dialog per opening
    assert "FilterMate/whats_new_seen" not in _Settings.values  # the real dialog records it, not run()


@pytest.mark.unit
def test_the_setup_asked_in_the_dialog_of_what_is_new_starts(plugin):
    plugin.config.parent.mkdir(parents=True)
    plugin.config.write_text("{}", encoding="utf-8")
    plugin._show_whats_new.side_effect = lambda: setattr(plugin, "_setup_asked", True) or True
    plugin.run()
    plugin.setup_with_agent.assert_called_once_with()


@pytest.mark.unit
@pytest.mark.parametrize("key", ["FilterMate/whats_new_seen", "FilterMate/discord_welcome_dismissed"])
def test_a_profile_that_recorded_a_dialog_is_no_first_install(plugin, key):
    """Its configuration was deleted or moved: the dialogs are shown as they always were."""
    _Settings.values[key] = 1
    assert plugin._first_install() is False


@pytest.mark.unit
def test_a_profile_that_cannot_be_read_is_no_first_install(plugin, monkeypatch):
    monkeypatch.setitem(sys.modules, _PKG + ".config.config", types.SimpleNamespace())  # no get_config_json_path
    assert plugin._first_install() is False
