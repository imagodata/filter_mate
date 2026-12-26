# -*- coding: utf-8 -*-
"""Ctrl+Z and Ctrl+Y typed in the QGIS panel of AGENT walk the steps of the agent (2026-11-18 audit).

``agent_has_focus`` is false as soon as AGENT leaves the dock (Undo and Redo of the action bar keep to the filters),
and the shortcuts of a panel (``keyboard_shortcuts_for``) ran the filters' Undo whatever panel had the focus.
"""
import ast
import pathlib
import types
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[3]
# With the panels window in zones (_zones_target, _zones_run) or its page edited (_page_step): not here, the shortcuts
# act as before.
_NAMES = ("_agent_panel_has_focus", "_on_undo_shortcut", "_on_redo_shortcut", "_page_step", "_zones_target", "_zones_run")


def _methods(focus):
    tree = ast.parse((_ROOT / "filter_mate_dockwidget.py").read_text(encoding="utf-8"))
    owner = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "FilterMateDockWidget")
    wanted = [node for node in owner.body if isinstance(node, ast.FunctionDef) and node.name in _NAMES]
    assert {node.name for node in wanted} == set(_NAMES)
    application = types.SimpleNamespace(focusWidget=lambda: focus)
    namespace = {"QtWidgets": types.SimpleNamespace(QApplication=application), "logger": MagicMock()}
    exec(compile(ast.fix_missing_locations(ast.Module(body=wanted, type_ignores=[])), "filter_mate_dockwidget.py",
                 "exec"), namespace)
    return namespace


class _Page:
    def __init__(self, inside=()):
        self._inside = list(inside)

    def isAncestorOf(self, widget):  # noqa: N802 - Qt name
        return widget in self._inside


class _Panel:
    """A QGIS panel with sections, one open; ``inside`` is what the page of AGENT holds, ``elsewhere`` what the
    other sections hold (the focus there is in the panel, not in AGENT)."""

    def __init__(self, members, inside=(), current="agent"):
        self.members, self._current = list(members), current
        self._pages = {"agent": _Page(inside)}

    def current(self):
        return self._current

    def page(self, key):
        return self._pages.get(key)


def _dock(focus, panel, chat=True):
    undo, redo = MagicMock(), MagicMock()
    undo.isEnabled.return_value = redo.isEnabled.return_value = True
    namespace = _methods(focus)
    dock = types.SimpleNamespace(
        _agent_chat=MagicMock() if chat else None, _fm_panels=types.SimpleNamespace(panel=lambda key: panel),
        widgets={"ACTION": {"UNDO_FILTER": {"WIDGET": undo}, "REDO_FILTER": {"WIDGET": redo}}},
        launchTaskEvent=MagicMock())
    for name in _NAMES:
        setattr(dock, name, types.MethodType(namespace[name], dock))
    return dock


def test_the_shortcuts_typed_in_the_panel_of_agent_walk_the_steps_of_the_agent():
    field = object()
    dock = _dock(field, _Panel(["agent"], [field]))
    dock._on_undo_shortcut()
    dock._on_redo_shortcut()
    dock._agent_chat._on_undo.assert_called_once_with()
    dock._agent_chat._on_redo.assert_called_once_with()
    dock.launchTaskEvent.assert_not_called()


def test_typed_anywhere_else_they_walk_the_filters():
    dock = _dock(object(), _Panel(["agent"], []))  # the focus is in the dock, or another panel
    dock._on_undo_shortcut()
    dock._on_redo_shortcut()
    assert [call.args for call in dock.launchTaskEvent.call_args_list] == [(False, "undo"), (False, "redo")]
    dock._agent_chat._on_undo.assert_not_called()


def test_with_agent_in_the_dock_there_is_no_panel_of_its_own_to_look_at():
    dock = _dock(object(), None)
    dock._on_undo_shortcut()
    dock.launchTaskEvent.assert_called_once_with(False, "undo")


def test_filtering_in_the_same_panel_keeps_the_filters():
    field = object()
    dock = _dock(field, _Panel(["agent", "filtering"], [field]))
    dock._on_undo_shortcut()
    dock.launchTaskEvent.assert_called_once_with(False, "undo")
    dock._agent_chat._on_undo.assert_not_called()


def test_without_the_agent_nothing_goes_to_it():
    field = object()
    dock = _dock(field, _Panel(["agent"], [field]), chat=False)
    dock._on_undo_shortcut()
    dock.launchTaskEvent.assert_called_once_with(False, "undo")


def test_no_focus_is_not_the_panel_of_agent():
    dock = _dock(None, _Panel(["agent"], []))
    dock._on_undo_shortcut()
    dock.launchTaskEvent.assert_called_once_with(False, "undo")


def test_exploring_open_in_the_panel_of_agent_keeps_the_filters():
    """A panel of AGENT and EXPLORING, EXPLORING open, the focus in its feature picker: the last turn of the agent
    must not be undone (layers can go with it) instead of the last filter."""
    picker = object()  # in the page of EXPLORING, not in the one of AGENT
    dock = _dock(picker, _Panel(["agent", "exploring"], [], current="exploring"))
    dock._on_undo_shortcut()
    dock._on_redo_shortcut()
    assert [call.args for call in dock.launchTaskEvent.call_args_list] == [(False, "undo"), (False, "redo")]
    dock._agent_chat._on_undo.assert_not_called()
    dock._agent_chat._on_redo.assert_not_called()


def test_a_focus_outside_the_page_of_agent_keeps_the_filters_even_while_it_is_open():
    """AGENT open in a panel with EXPLORING, the focus in the rail of the panel or its title: not in the page."""
    dock = _dock(object(), _Panel(["agent", "exploring"], [], current="agent"))
    dock._on_undo_shortcut()
    dock.launchTaskEvent.assert_called_once_with(False, "undo")


def test_agent_open_with_exploring_in_its_panel_takes_the_shortcuts_in_its_page():
    field = object()
    dock = _dock(field, _Panel(["agent", "exploring"], [field], current="agent"))
    dock._on_undo_shortcut()
    dock._agent_chat._on_undo.assert_called_once_with()
    dock.launchTaskEvent.assert_not_called()


def test_in_the_zones_of_the_panels_window_they_walk_the_panel_of_the_control_the_keyboard_is_in():
    dock = _dock(object(), _Panel(["agent"], []))
    modules = MagicMock()
    modules.panel_state.return_value = {"undo": True, "redo": True, "busy": False}
    dock._fm_modules = modules
    dock._fm_panels.zones_focus = lambda: "module_m3"
    dock._on_undo_shortcut()
    dock._on_redo_shortcut()
    assert [call.args for call in modules.run.call_args_list] == [("m3", "undo"), ("m3", "redo")]
    dock.launchTaskEvent.assert_not_called()
    dock._agent_chat._on_undo.assert_not_called()
    modules.run.reset_mock()
    dock._fm_panels.zones_focus = lambda: None  # in the window, in no control: no panel, nothing
    dock._on_undo_shortcut()
    dock._on_redo_shortcut()
    modules.run.assert_not_called()
    dock.launchTaskEvent.assert_not_called()
