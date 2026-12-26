# -*- coding: utf-8 -*-
"""H16 (audit of 2026-12-08): Ctrl+Y redoes on every system, as the tooltips say.

``QKeySequence.StandardKey.Redo`` is Ctrl+Shift+Z under Linux, so Ctrl+Y did nothing there; where it is already
Ctrl+Y (Windows), a second shortcut on the same keys would make both ambiguous, so neither would fire.
"""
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


@pytest.fixture(autouse=True)
def real_qt(monkeypatch):
    for name, value in (("QtCore", QtCore), ("QtGui", QtGui), ("QtWidgets", QtWidgets)):
        monkeypatch.setitem(sys.modules, "qgis.PyQt." + name, value)


def _methods():
    tree = ast.parse((_ROOT / "filter_mate_dockwidget.py").read_text(encoding="utf-8"))
    owner = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "FilterMateDockWidget")
    methods = [node for node in owner.body if isinstance(node, ast.FunctionDef)
               and node.name in ("keyboard_shortcuts_for", "_on_ctrl_y")]
    namespace = {"Qt": QtCore.Qt}
    exec(compile(ast.fix_missing_locations(ast.Module(body=methods, type_ignores=[])), "filter_mate_dockwidget.py",
                 "exec"), namespace)
    return namespace


def _dock(calls):
    namespace = _methods()
    dock = types.SimpleNamespace(
        _on_reload_layers_shortcut=lambda: calls.append("reload"), _on_undo_shortcut=lambda: calls.append("undo"),
        _on_redo_shortcut=lambda: calls.append("redo"), _toggle_layout_editing=lambda: calls.append("edit"))
    dock._on_ctrl_y = lambda: namespace["_on_ctrl_y"](dock)  # a namespace takes no weak reference
    return dock, types.MethodType(namespace["keyboard_shortcuts_for"], dock)


def _keys(shortcut):
    return list(shortcut.keys()) if hasattr(shortcut, "keys") else [shortcut.key()]


def _system(monkeypatch, redo):
    """QtGui as a system whose standard Redo is ``redo`` (Ctrl+Shift+Z under GNOME and KDE, Ctrl+Y under Windows)."""
    class KeySequence(QtGui.QKeySequence):
        StandardKey = types.SimpleNamespace(Undo=QtGui.QKeySequence("Ctrl+Z"), Redo=QtGui.QKeySequence(redo))

        @staticmethod
        def keyBindings(key):  # noqa: N802 - Qt name
            return [key]

    monkeypatch.setitem(sys.modules, "qgis.PyQt.QtGui", types.SimpleNamespace(QKeySequence=KeySequence))


@pytest.mark.parametrize("redo", ["Ctrl+Shift+Z", "Ctrl+Y"])
def test_ctrl_y_redoes_once_whatever_the_system_binds_to_redo(monkeypatch, redo):
    _system(monkeypatch, redo)
    calls = []
    dock, shortcuts_for = _dock(calls)
    widget = QtWidgets.QWidget()
    reload_, undo, redo_shortcut = shortcuts_for(widget)
    ctrl_y = QtGui.QKeySequence("Ctrl+Y")
    holders = [s for s in widget.findChildren(QtWidgets.QShortcut) if ctrl_y in _keys(s)]
    assert len(holders) == 1
    holders[0].activated.emit()
    assert calls == ["redo"]
    assert ctrl_y not in _keys(undo) + _keys(reload_)
    assert QtGui.QKeySequence(redo) in _keys(redo_shortcut)


@pytest.mark.parametrize("field", [QtWidgets.QLineEdit, QtWidgets.QPlainTextEdit, QtWidgets.QTextEdit,
                                   QtWidgets.QSpinBox])
def test_ctrl_y_typed_in_a_field_does_not_redo_the_map(monkeypatch, field):
    """Review: under Linux a field does not claim Ctrl+Y (its Redo is Ctrl+Shift+Z): typed in the input of the chat
    or an expression, it redid a turn of the agent or a filter. Ctrl+Shift+Z there stays the Redo of the field."""
    _system(monkeypatch, "Ctrl+Shift+Z")
    calls = []
    dock, shortcuts_for = _dock(calls)
    widget = QtWidgets.QWidget()
    shortcuts_for(widget)
    typed_in = field(widget)
    monkeypatch.setattr(QtWidgets.QApplication, "focusWidget", staticmethod(lambda: typed_in))
    ctrl_y = QtGui.QKeySequence("Ctrl+Y")
    next(s for s in widget.findChildren(QtWidgets.QShortcut) if ctrl_y in _keys(s)).activated.emit()
    assert calls == []
    typed_in.leaves_redo = lambda: False  # a field of a panel (ui/widgets/row_controls.py) being typed in
    next(s for s in widget.findChildren(QtWidgets.QShortcut) if ctrl_y in _keys(s)).activated.emit()
    assert calls == []
    typed_in.leaves_redo = lambda: True
    next(s for s in widget.findChildren(QtWidgets.QShortcut) if ctrl_y in _keys(s)).activated.emit()
    assert calls == ["redo"]
    calls.clear()
    monkeypatch.setattr(QtWidgets.QApplication, "focusWidget", staticmethod(lambda: QtWidgets.QPushButton(widget)))
    next(s for s in widget.findChildren(QtWidgets.QShortcut) if ctrl_y in _keys(s)).activated.emit()
    assert calls == ["redo"]
