# -*- coding: utf-8 -*-
"""Ctrl+PgDown and Ctrl+PgUp of the dock: the next tab of its row and the one before (18/12/2026: changing tab took
the mouse). The shortcuts are those of the dock alone, and ask the row to step (``DuoView.step``)."""
import ast
import pathlib
import sys
import types

import pytest

QtCore = pytest.importorskip("PyQt5.QtCore")
from PyQt5 import QtGui, QtWidgets  # noqa: E402

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
NAMES = ("keyboard_shortcuts_for", "_on_step_tab", "_on_ctrl_y")


@pytest.fixture(autouse=True)
def real_qt(monkeypatch):
    for name, value in (("QtCore", QtCore), ("QtGui", QtGui), ("QtWidgets", QtWidgets)):
        monkeypatch.setitem(sys.modules, "qgis.PyQt." + name, value)


@pytest.fixture
def dock():
    """A widget with the methods of the dock that make its shortcuts; ``dock.steps``: what its row was asked."""
    tree = ast.parse((_ROOT / "filter_mate_dockwidget.py").read_text(encoding="utf-8"))
    owner = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "FilterMateDockWidget")
    methods = [node for node in owner.body if isinstance(node, ast.FunctionDef) and node.name in NAMES]
    namespace = {"Qt": QtCore.Qt}
    exec(compile(ast.fix_missing_locations(ast.Module(body=methods, type_ignores=[])), "filter_mate_dockwidget.py",
                 "exec"), namespace)
    widget = QtWidgets.QWidget()
    for name in NAMES:
        setattr(widget, name, types.MethodType(namespace[name], widget))
    for name in ("_on_reload_layers_shortcut", "_on_undo_shortcut", "_on_redo_shortcut", "_toggle_layout_editing"):
        setattr(widget, name, lambda: None)
    widget.steps = []
    widget._fm_sections = types.SimpleNamespace(view=types.SimpleNamespace(step=widget.steps.append))
    yield widget
    widget.deleteLater()


def _held(widget, keys):
    wanted = QtGui.QKeySequence(keys)
    return [shortcut for shortcut in widget.findChildren(QtWidgets.QShortcut) if shortcut.key() == wanted]


def test_the_dock_steps_its_row_forth_and_back(dock):
    dock.keyboard_shortcuts_for(dock)
    (forth,), (back,) = _held(dock, "Ctrl+PgDown"), _held(dock, "Ctrl+PgUp")
    assert all(shortcut.context() == QtCore.Qt.ShortcutContext.WidgetWithChildrenShortcut for shortcut in (forth, back))
    forth.activated.emit()
    back.activated.emit()
    forth.activated.emit()
    assert dock.steps == [True, False, True]


def test_the_window_of_panels_and_a_section_in_its_own_panel_have_none(dock):
    """They take F5, Ctrl+Z and Ctrl+Y of the dock, not the walk of a row they do not show."""
    other = QtWidgets.QWidget()
    assert len(dock.keyboard_shortcuts_for(other)) == 3
    assert not _held(other, "Ctrl+PgDown") and not _held(other, "Ctrl+PgUp")
    other.deleteLater()


def test_without_a_row_the_keys_do_nothing(dock):
    dock.keyboard_shortcuts_for(dock)
    (forth,) = _held(dock, "Ctrl+PgDown")
    dock._fm_sections = types.SimpleNamespace(view=None)  # the sections listed by rails or headers
    forth.activated.emit()
    del dock._fm_sections  # before the sections are built
    forth.activated.emit()

    def gone(_forth):
        raise RuntimeError("wrapped C/C++ object has been deleted")
    dock._fm_sections = types.SimpleNamespace(view=types.SimpleNamespace(step=gone))
    forth.activated.emit()  # the row went with the dock: no error
    assert dock.steps == []
