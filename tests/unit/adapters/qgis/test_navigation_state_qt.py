"""The navigation state kept on the map canvas survives the loss of its sip wrapper (real Qt, offscreen).

The canvas is made by QGIS: the Python wrapper ``iface.mapCanvas()`` gives is dropped when nothing in Python holds it,
and the attributes set on it go with it. Each ``navigation_stamp`` then made a watcher of its own, every one kept by
the canvas and connected to its signals; a running transition was no longer found to be cancelled.
"""
import ast
import os
import pathlib
import sys
import types

import pytest

try:
    from PyQt6 import QtCore, QtWidgets
except ImportError:
    QtWidgets = pytest.importorskip('PyQt5.QtWidgets')
    from PyQt5 import QtCore

pytestmark = pytest.mark.unit
ROOT = pathlib.Path(__file__).resolve().parents[4]
_APP = None  # the application must outlive the widgets


def _namespace(file_name, names, monkeypatch, **extra):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    global _APP
    _APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setitem(sys.modules, 'qgis.PyQt.QtCore', QtCore)
    tree = ast.parse((ROOT / file_name).read_text(encoding='utf-8'))
    wanted = [node for node in tree.body
              if (isinstance(node, ast.FunctionDef) and node.name in names)
              or (isinstance(node, ast.Assign) and any(getattr(t, 'id', '') in names for t in node.targets))]
    namespace = dict(extra)
    exec(compile(ast.fix_missing_locations(ast.Module(body=wanted, type_ignores=[])), file_name, 'exec'), namespace)
    return namespace


class _Canvas(QtWidgets.QWidget):
    extentsChanged = QtCore.pyqtSignal()  # noqa: N815 - Qt name
    rotationChanged = QtCore.pyqtSignal(float)  # noqa: N815 - Qt name

    def extent(self):
        return types.SimpleNamespace(xMinimum=lambda: 0, yMinimum=lambda: 0, xMaximum=lambda: 1, yMaximum=lambda: 1)


def test_the_navigation_watcher_is_found_again_when_the_wrapper_lost_its_attributes(monkeypatch):
    namespace = _namespace('adapters/qgis/async_query.py', ('NAVIGATION_WATCHER', '_navigation_watcher',
                                                              'navigation_stamp', '_watcher', '_WATCHER_CLASS'),
                           monkeypatch, _WATCHER_CLASS=None)
    stamp = namespace['navigation_stamp']
    canvas = _Canvas()
    first = stamp(canvas)
    canvas.extentsChanged.emit()
    for name in ('_filtermate_navigation_revision', '_filtermate_navigation_watcher'):
        delattr(canvas, name)  # the wrapper was dropped and made again
    second = stamp(canvas)
    assert (first[0], second[0]) == (0, 1)  # the same count goes on: a new watcher would have said 0
    canvas.extentsChanged.emit()
    assert stamp(canvas)[0] == 2
    assert len(canvas.findChildren(QtCore.QObject, namespace['NAVIGATION_WATCHER'])) == 1
    canvas.deleteLater()


def test_a_transition_is_found_by_its_name_when_the_wrapper_lost_its_attribute(monkeypatch):
    namespace = _namespace('adapters/qgis/navigation.py', ('TRANSITION_NAME', '_running_transition',
                                                             'stop_navigation'), monkeypatch)

    class Transition(QtCore.QObject):
        _filtermate_zoom_transition = True

        def __init__(self, parent):
            super().__init__(parent)
            self.setObjectName(namespace['TRANSITION_NAME'])
            self.cancelled = 0

        def cancel(self):
            self.cancelled += 1

    canvas = _Canvas()
    transition = Transition(canvas)
    namespace['stop_navigation'](canvas)  # no attribute on the canvas: found among its children
    assert transition.cancelled == 1
    canvas._filtermate_transition = transition
    namespace['stop_navigation'](canvas)
    assert transition.cancelled == 2
    namespace['stop_navigation'](_Canvas())  # nothing running: nothing to do
    canvas.deleteLater()
