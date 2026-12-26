# -*- coding: utf-8 -*-
"""
The very first opening of FilterMate in a profile of QGIS shows no dialog (filter_mate.py, methods extracted with
ast: the module cannot be imported outside QGIS).

2026-12-23, audit of the interface: the first thing a new user saw was a modal « What's new in FilterMate », about
changes to a product they had never opened, and the AGENT section then showed a card « Set up FilterMate? » in front
of its welcome. What is new is for an update; the Discord invitation waits for the next opening, as before; the
setup starts from the link of the welcome, from the menu, or from the button of the dialog of what is new.

A first install is told by the constructor: the start of the plugin (initGui) already writes config.json, well before
the panel is opened, and QGIS may be closed in between.
"""
import ast
import os
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

_PLUGIN = Path(__file__).resolve().parents[2] / "filter_mate.py"
_NAMES = ["_first_install", "_note_first_install", "_first_opening", "_take_saved_before", "run"]


class _Settings:
    """QSettings: one store for every instance."""

    values = {}

    def contains(self, key):
        return key in _Settings.values

    def value(self, key, default=None, type=None):  # noqa: A002 - Qt name
        return _Settings.values.get(key, default)

    def setValue(self, key, value):  # noqa: N802 - Qt name
        _Settings.values[key] = value

    def remove(self, key):
        _Settings.values.pop(key, None)


def _constant(cls, name):
    return next(n.value.value for n in cls.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == name)


@pytest.fixture
def profile(tmp_path):
    """A profile of QGIS: ``profile.config`` is its config.json (absent), ``profile.plugin()`` what QGIS makes at
    each of its starts (the constructor notes a first install, then the start of the plugin writes the file)."""
    tree = ast.parse(_PLUGIN.read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "FilterMate")
    methods = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in _NAMES]
    assert sorted(n.name for n in methods) == sorted(_NAMES)
    config = tmp_path / "FilterMate" / "config.json"
    _Settings.values = {}
    state = types.SimpleNamespace(config=config, path=lambda: str(config), version=_constant(cls, "WHATS_NEW_VERSION"),
                                  pending=_constant(cls, "FIRST_OPENING_KEY"))
    namespace = {"logger": MagicMock(), "QSettings": _Settings, "os": os,
                 "get_config_json_path": lambda: state.path(),
                 "get_profile_config_json_path": lambda: str(config),
                 "FilterMateApp": lambda _plugin_dir: types.SimpleNamespace(run=lambda: None, dockwidget=MagicMock())}
    exec(compile(ast.Module(body=methods, type_ignores=[]), str(_PLUGIN), "exec"), namespace)

    def plugin():
        made = types.SimpleNamespace(
            iface=MagicMock(), pluginIsActive=False, app=None, plugin_dir=str(tmp_path), tr=lambda message: message,
            WHATS_NEW_VERSION=state.version, FIRST_OPENING_KEY=state.pending, onClosePlugin=MagicMock(),
            _show_whats_new=MagicMock(return_value=False), _show_discord_welcome=MagicMock(),
            _init_extensions_dockwidget_ui=MagicMock(), setup_with_agent=MagicMock(),
            _note_invalid_features=MagicMock(return_value=False))
        for name in _NAMES:
            setattr(made, name, types.MethodType(namespace[name], made))
        made._note_first_install()  # the constructor
        config.parent.mkdir(parents=True, exist_ok=True)  # initGui: the configuration of the profile is written
        config.write_text("{}", encoding="utf-8")
        return made

    state.plugin = plugin
    return state


@pytest.mark.unit
def test_a_first_install_opens_on_the_panel_without_a_dialog(profile):
    plugin = profile.plugin()
    # What changed up to this version is kept as seen at once: the dialog comes with the next update only.
    assert _Settings.values == {"FilterMate/whats_new_seen": profile.version, profile.pending: True}
    plugin.run()
    plugin._show_whats_new.assert_not_called()
    plugin._show_discord_welcome.assert_not_called()
    plugin.setup_with_agent.assert_not_called()  # the welcome of AGENT has its link: nothing starts by itself
    plugin.app.dockwidget.install_agent_panel.assert_called_once_with(plugin)
    plugin.iface.messageBar().pushCritical.assert_not_called()
    assert _Settings.values == {"FilterMate/whats_new_seen": profile.version}


@pytest.mark.unit
def test_qgis_closed_before_the_panel_was_ever_opened(profile):
    """The start of the plugin writes its configuration: at the next start of QGIS the profile no longer looks
    new, and the first opening is still the first."""
    profile.plugin()
    plugin = profile.plugin()  # QGIS started again
    assert _Settings.values[profile.pending] is True
    plugin.run()
    plugin._show_whats_new.assert_not_called()
    plugin._show_discord_welcome.assert_not_called()


@pytest.mark.unit
def test_the_discord_invitation_waits_for_the_next_opening(profile):
    profile.plugin().run()
    plugin = profile.plugin()  # QGIS started again
    plugin.run()
    plugin._show_whats_new.assert_called_once_with()  # seen: it answers False, as the real one
    plugin._show_discord_welcome.assert_called_once_with()


@pytest.mark.unit
def test_an_update_still_says_what_is_new(profile):
    """A profile that had FilterMate: its configuration is there, whatever the dialogs it has seen."""
    profile.config.parent.mkdir(parents=True)
    profile.config.write_text("{}", encoding="utf-8")
    plugin = profile.plugin()
    assert _Settings.values == {}  # the real dialog records what it showed, not the constructor
    plugin._show_whats_new.return_value = True
    plugin.run()
    plugin._show_whats_new.assert_called_once_with()
    plugin._show_discord_welcome.assert_not_called()  # one dialog per opening


@pytest.mark.unit
def test_the_setup_asked_in_the_dialog_of_what_is_new_starts(profile):
    profile.config.parent.mkdir(parents=True)
    profile.config.write_text("{}", encoding="utf-8")
    plugin = profile.plugin()
    plugin._show_whats_new.side_effect = lambda: setattr(plugin, "_setup_asked", True) or True
    plugin.run()
    plugin.setup_with_agent.assert_called_once_with()


@pytest.mark.unit
@pytest.mark.parametrize("key", ["FilterMate/whats_new_seen", "FilterMate/discord_welcome_dismissed"])
def test_a_profile_that_recorded_a_dialog_is_no_first_install(profile, key):
    """Its configuration was deleted or moved: the dialogs are shown as they always were."""
    _Settings.values[key] = 1
    plugin = profile.plugin()
    assert _Settings.values == {key: 1}
    plugin.run()
    plugin._show_whats_new.assert_called_once_with()


@pytest.mark.unit
def test_a_profile_whose_configuration_is_kept_elsewhere_is_no_first_install(profile, tmp_path):
    """The file of the profile names another folder (a profile of QGIS 4 that shares the one of QGIS 3), whose own
    file is not there: the profile had FilterMate all the same (review of 2026-12-23)."""
    profile.config.parent.mkdir(parents=True)
    profile.config.write_text('{"APP": {"OPTIONS": {"APP_SQLITE_PATH": {"value": "elsewhere"}}}}', encoding="utf-8")
    profile.path = lambda: str(tmp_path / "elsewhere" / "config.json")
    plugin = profile.plugin()
    assert _Settings.values == {}
    plugin.run()
    plugin._show_whats_new.assert_called_once_with()


@pytest.mark.unit
def test_a_profile_that_cannot_be_read_is_no_first_install(profile):
    def unreadable():
        raise OSError("no profile folder")

    profile.path = unreadable
    plugin = profile.plugin()
    assert _Settings.values == {}
    plugin.run()
    plugin._show_whats_new.assert_called_once_with()


@pytest.mark.unit
@pytest.mark.parametrize("watch, told", (
    (types.SimpleNamespace(stop=lambda: ("a", "b", 7.5)), ("a", "b", 7.5)),
    (types.SimpleNamespace(stop=MagicMock(side_effect=ValueError)), None),
    (None, None)))
def test_the_app_is_told_before_it_runs_of_what_was_saved_before(profile, watch, told):
    """« Save as » made before FilterMate is opened (SavedBeforeOpening): once, and whatever it answers."""
    plugin, seen = profile.plugin(), []
    app = types.SimpleNamespace(dockwidget=None, run=lambda: seen.append(app.saved_before))
    plugin.run.__func__.__globals__["FilterMateApp"] = lambda _plugin_dir: app
    plugin._saved_before = watch
    plugin.run()
    assert seen == [told] and plugin._saved_before is None and plugin._take_saved_before() is None
