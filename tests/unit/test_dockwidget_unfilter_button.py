# -*- coding: utf-8 -*-
"""The dock leaves the Unfilter button to its controller (final review of the smart unfilter, 2026-12-01).

* ``select_tabTools_index`` ran ``UNFILTER.setEnabled(section_active('filtering'))`` at the end of every project-layers
  update and dock task: greyed with FILTERING off while layers were filtered, enabled with nothing filtered. It now
  asks the controller (``refresh_enabled``), the one owner of the button's state.
* Only the user's click asks the controller (``on_unfilter_clicked``); ``launchTaskEvent('unfilter')``, called by
  scripts and headless checks, runs the task as before, never a modal menu.
* The dock tears the controller down when the plugin unloads (``release_qgis_connections``), whether or not the
  controller integration was set up.

The methods are taken out of the module with ast and run on stand-ins: the dock module is never imported.
"""
import ast
import logging
import types
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

_ROOT = Path(__file__).resolve().parents[2]
_DOCK = _ROOT / "filter_mate_dockwidget.py"
_SIGNALS = _ROOT / "ui" / "managers" / "dockwidget_signal_manager.py"
_CONFIGURATION = _ROOT / "ui" / "managers" / "configuration_manager.py"


def _function(path, class_name, name, namespace=None):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == class_name)
    method = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == name)
    namespace = {} if namespace is None else namespace
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"), namespace)
    return namespace[name]


def _bind(instance, path, class_name, name, namespace=None):
    setattr(instance, name, types.MethodType(_function(path, class_name, name, namespace), instance))


ACTIONS = ['FILTER', 'UNDO_FILTER', 'REDO_FILTER', 'UNFILTER', 'EXPORT', 'QFIELDCLOUD']


def _tools_dock(unfilter_menu, filtering=False, exporting=True):
    dock = SimpleNamespace(widgets_initialized=True, _action_bar_manager=None, set_exporting_properties=MagicMock(),
                           undoRedoStateRequested=MagicMock(), _unfilter_menu=unfilter_menu)
    dock.widgets = {"DOCK": {"TOOLS": {"WIDGET": MagicMock()}},
                    "ACTION": {name: {"WIDGET": MagicMock()} for name in ACTIONS}}
    dock._section_index = lambda toolbox: 1
    dock.section_active = lambda key: {"filtering": filtering, "exporting": exporting}[key]
    _bind(dock, _DOCK, "FilterMateDockWidget", "select_tabTools_index", {"logger": logging.getLogger("t")})
    return dock


def _button(dock, name):
    return dock.widgets["ACTION"][name]["WIDGET"]


# --- select_tabTools_index -------------------------------------------------------------------------------------------

def test_select_tab_tools_index_leaves_unfilter_to_its_controller_with_filtering_closed():
    controller = MagicMock()
    dock = _tools_dock(controller, filtering=False)
    dock.select_tabTools_index()
    _button(dock, "UNFILTER").setEnabled.assert_not_called()
    controller.refresh_enabled.assert_called_once_with()
    _button(dock, "FILTER").setEnabled.assert_called_once_with(False)  # the other buttons follow their section
    _button(dock, "EXPORT").setEnabled.assert_called_once_with(True)


def test_select_tab_tools_index_does_not_turn_unfilter_on_with_filtering_open():
    controller = MagicMock()
    dock = _tools_dock(controller, filtering=True)
    dock.select_tabTools_index()
    _button(dock, "UNFILTER").setEnabled.assert_not_called()
    controller.refresh_enabled.assert_called_once_with()
    _button(dock, "FILTER").setEnabled.assert_called_once_with(True)


def test_select_tab_tools_index_without_a_controller_keeps_the_historical_rule():
    dock = _tools_dock(None, filtering=False)
    dock.select_tabTools_index()
    _button(dock, "UNFILTER").setEnabled.assert_called_once_with(False)


# --- the click -------------------------------------------------------------------------------------------------------

def _click_dock(unfilter_menu):
    dock = SimpleNamespace(_unfilter_menu=unfilter_menu, launchTaskEvent=MagicMock())
    _bind(dock, _DOCK, "FilterMateDockWidget", "on_unfilter_clicked")
    return dock


def test_a_click_taken_by_the_controller_launches_no_task():
    controller = MagicMock()
    controller.handle_click.return_value = True
    dock = _click_dock(controller)
    dock.on_unfilter_clicked(False)
    dock.launchTaskEvent.assert_not_called()


def test_a_click_the_controller_leaves_runs_the_unfilter_task():
    controller = MagicMock()
    controller.handle_click.return_value = False
    dock = _click_dock(controller)
    dock.on_unfilter_clicked(False)
    dock.launchTaskEvent.assert_called_once_with(False, 'unfilter')


def test_a_click_without_a_controller_runs_the_unfilter_task():
    dock = _click_dock(None)
    dock.on_unfilter_clicked()
    dock.launchTaskEvent.assert_called_once_with(False, 'unfilter')


def test_the_unfilter_button_asks_its_controller_before_the_custom_tab_shown():
    """17/12/2026: the active layer is unfiltered, whichever panel shows; the panel gives it back (``release``)."""
    menu = MagicMock()
    menu.handle_click.return_value = True
    dock = _click_dock(menu)
    dock._fm_modules = SimpleNamespace(take_action=MagicMock(return_value=True))
    dock.on_unfilter_clicked()
    dock._fm_modules.take_action.assert_not_called()
    dock.launchTaskEvent.assert_not_called()


def test_a_click_left_to_the_custom_tab_shown_launches_no_task():
    """Its layers were emptied elsewhere: the panel lets go of them, and says it."""
    menu = MagicMock()
    menu.handle_click.return_value = False
    dock = _click_dock(menu)
    dock._fm_modules = SimpleNamespace(take_action=MagicMock(return_value=True))
    dock.on_unfilter_clicked()
    dock._fm_modules.take_action.assert_called_once_with('unfilter')
    dock.launchTaskEvent.assert_not_called()


@pytest.mark.parametrize('command', ['filter', 'undo', 'redo', 'unfilter'])
def test_shared_actions_reach_the_active_custom_tab_once_and_skip_the_legacy_engine(command):
    modules = SimpleNamespace(take_action=MagicMock(return_value=True))
    legacy = MagicMock()
    dock = SimpleNamespace(_fm_modules=modules, _controller_integration=legacy)
    _function(_DOCK, 'FilterMateDockWidget', 'launchTaskEvent')(dock, False, command)
    modules.take_action.assert_called_once_with(command)
    legacy.delegate_point_cloud_task.assert_not_called()


def test_launch_task_event_never_asks_the_controller():
    """Scripts and headless checks call launchTaskEvent('unfilter'): no modal bubble, no direct path there."""
    tree = ast.parse(_DOCK.read_text(encoding="utf-8"))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "FilterMateDockWidget")
    launch = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "launchTaskEvent")
    assert "handle_click" not in ast.unparse(launch) and "_unfilter_menu" not in ast.unparse(launch)


def _reconnected_handler(owner, launcher):
    """The handler force_reconnect_action_signals connects to the Unfilter button's ``clicked``."""
    widgets = {name: MagicMock() for name in ('pushButton_action_filter', 'pushButton_action_unfilter',
                                              'pushButton_action_undo_filter', 'pushButton_action_redo_filter',
                                              'pushButton_action_export')}
    for name, widget in widgets.items():
        setattr(launcher, name, widget)
    owner.force_reconnect_action_signals()
    connect = widgets['pushButton_action_unfilter'].clicked.connect
    connect.assert_called_once()
    return connect.call_args.args[0], widgets


def test_the_dock_reconnects_the_unfilter_click_to_the_controller_path():
    dock = SimpleNamespace(_signal_connection_states={}, launchTaskEvent=MagicMock(), on_unfilter_clicked=MagicMock())
    _bind(dock, _DOCK, "FilterMateDockWidget", "force_reconnect_action_signals")
    handler, widgets = _reconnected_handler(dock, dock)
    handler(False)
    dock.on_unfilter_clicked.assert_called_once_with(False)
    dock.launchTaskEvent.assert_not_called()
    widgets['pushButton_action_filter'].clicked.connect.call_args.args[0](False)
    dock.launchTaskEvent.assert_called_once_with(False, 'filter')


def test_the_signal_manager_reconnects_the_unfilter_click_to_the_controller_path():
    dock = SimpleNamespace(launchTaskEvent=MagicMock(), on_unfilter_clicked=MagicMock())
    manager = SimpleNamespace(dockwidget=dock, _signal_connection_states={})
    _bind(manager, _SIGNALS, "DockwidgetSignalManager", "force_reconnect_action_signals",
          {"logger": logging.getLogger("t")})
    handler, _widgets = _reconnected_handler(manager, dock)
    handler(False)
    dock.on_unfilter_clicked.assert_called_once_with(False)
    dock.launchTaskEvent.assert_not_called()


def test_the_widget_configuration_sends_the_unfilter_click_to_the_controller_path():
    tree = ast.parse(_CONFIGURATION.read_text(encoding="utf-8"))
    entries = [node for node in ast.walk(tree) if isinstance(node, ast.Dict)
               and any(isinstance(key, ast.Constant) and key.value == "UNFILTER" for key in node.keys)]
    assert entries, "the UNFILTER entry of the widgets is gone"
    entry = next(value for key, value in zip(entries[0].keys, entries[0].values)
                 if isinstance(key, ast.Constant) and key.value == "UNFILTER")
    signals = next(value for key, value in zip(entry.keys, entry.values) if key.value == "SIGNALS")
    text = ast.unparse(signals)
    assert "on_unfilter_clicked" in text and "launchTaskEvent" not in text, text


# --- unload ----------------------------------------------------------------------------------------------------------

def _released_dock(unfilter_menu):
    dock = MagicMock()
    dock._unfilter_menu = unfilter_menu
    dock.widgets = {}
    namespace = {"logger": logging.getLogger("t"), "_active_dockwidget": None, "_MAX_SELECTION_CONNECTIONS": 2}
    dock.release_qgis_connections = types.MethodType(
        _function(_DOCK, "FilterMateDockWidget", "release_qgis_connections", namespace), dock)
    return dock


def test_release_tears_the_unfilter_controller_down():
    """Runs on every unload, also when the controller integration was never set up (its teardown then returns)."""
    controller = MagicMock()
    dock = _released_dock(controller)
    dock.release_qgis_connections()
    controller.teardown.assert_called_once_with()
    assert dock._unfilter_menu is None


def test_release_goes_on_when_the_controller_teardown_fails():
    controller = MagicMock()
    controller.teardown.side_effect = RuntimeError("deleted")
    dock = _released_dock(controller)
    dock.release_qgis_connections()
    assert dock._released is True and dock._unfilter_menu is None


def test_release_tears_the_shared_widgets_driver_down_without_an_agent_panel():
    dock = _released_dock(None)
    dock._agent_chat = None
    dock.release_qgis_connections()
    dock._fm_widgets_driver.teardown.assert_called_once_with()


def test_release_goes_on_when_the_widgets_driver_teardown_fails():
    controller = MagicMock()
    dock = _released_dock(controller)
    dock._fm_widgets_driver.teardown.side_effect = RuntimeError("deleted")
    dock.release_qgis_connections()
    controller.teardown.assert_called_once_with()
    assert dock._released is True and dock._unfilter_menu is None
