"""The menus of the dock opened by a click (``ui/controllers/coverage_dock_extras.py``): dressed as a bubble, and
deleted once closed instead of piling up on their button. Real Qt widgets, offscreen."""
import ast
import importlib
import os
import pathlib
import sys
import types

import pytest

try:
    from PyQt6 import QtCore, QtGui, QtWidgets
except ImportError:
    QtWidgets = pytest.importorskip('PyQt5.QtWidgets')
    from PyQt5 import QtCore, QtGui

pytestmark = pytest.mark.unit
ROOT = pathlib.Path(__file__).resolve().parents[3]
PREFIX = '_fm_dock_menus_test'
METHODS = ('_object_target_menu', '_on_pc_object_context_menu', '_zone_shape_menu', '_on_pc_zone_context_menu',
           '_popup')


@pytest.fixture
def dock_menus(monkeypatch):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    for name, module in (('QtCore', QtCore), ('QtGui', QtGui), ('QtWidgets', QtWidgets)):
        monkeypatch.setitem(sys.modules, 'qgis.PyQt.' + name, module)
    for suffix, path in (('', ROOT), ('.ui', ROOT / 'ui'), ('.ui.widgets', ROOT / 'ui/widgets'),
                         ('.ui.styles', ROOT / 'ui/styles'),
                         # a bare package: its __init__ pulls every controller, and their Qt base classes with it
                         ('.ui.controllers', ROOT / 'ui/controllers')):
        package = types.ModuleType(PREFIX + suffix)
        package.__path__ = [str(path)]
        monkeypatch.setitem(sys.modules, PREFIX + suffix, package)
    bubble_menu = importlib.import_module(PREFIX + '.ui.widgets.bubble_menu')
    tree = ast.parse((ROOT / 'ui/controllers/coverage_dock_extras.py').read_text(encoding='utf-8'))
    owner = next(node for node in tree.body if isinstance(node, ast.ClassDef) and '_object_target_menu' in
                 {n.name for n in node.body if isinstance(n, ast.FunctionDef)})
    wanted = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'delete_when_closed']
    wanted += [node for node in owner.body if isinstance(node, ast.FunctionDef) and node.name in METHODS]
    assert len(wanted) == len(METHODS) + 1
    namespace = {'__package__': PREFIX + '.ui.controllers', 'Any': object, 'QTimer': QtCore.QTimer}
    exec(compile(ast.fix_missing_locations(ast.Module(body=wanted, type_ignores=[])), 'extras', 'exec'), namespace)
    opened = []

    def fake_exec(menu, *_args):
        """What a click does, without the nested loop: the menu opens, a choice is made, it closes."""
        opened.append(menu)
        menu.show()
        app.processEvents()
        menu.hide()

    monkeypatch.setattr(QtWidgets.QMenu, 'exec', fake_exec)
    button = QtWidgets.QPushButton('...')
    chosen = []
    controller = types.SimpleNamespace(_pc_panel=None, _on_point_cloud_object_target=chosen.append)
    dock = types.SimpleNamespace(tr=lambda text: text, _controller=controller, _pc_zone_shape='rectangle',
                                 _tools={'object': button, 'zone': button}, set_pc_zone_shape=chosen.append,
                                 dockwidget=types.SimpleNamespace(),  # no layout editor: no "configure" entry
                                 _append_reset_action=lambda _menu: None)  # the Reset entry has its own test
    for name in METHODS:
        setattr(dock, name, types.MethodType(namespace[name], dock))
    dock._on_pc_object_context_menu.__func__.__globals__['PC_OBJECT_BUTTON'] = 'object'
    yield app, bubble_menu, dock, button, opened, chosen, namespace
    button.deleteLater()
    app.processEvents()


def _alive(menu):
    try:
        menu.objectName()
        return True
    except RuntimeError:
        return False


def _settle(app):
    for _ in range(3):
        app.processEvents()
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def test_the_right_click_menus_are_bubbles_and_go_once_closed(dock_menus):
    app, bubble_menu, dock, button, opened, _chosen, _ns = dock_menus
    for handler in (dock._on_pc_object_context_menu, dock._on_pc_zone_context_menu):
        opened.clear()
        if handler.__name__ == '_on_pc_zone_context_menu':
            handler(QtCore.QPoint(2, 2), 'zone')
        else:
            handler(QtCore.QPoint(2, 2))
        menu = opened[0]
        assert bubble_menu.look_of(menu) is not None  # dressed
        _settle(app)
        assert not _alive(menu)  # not left on the button
        assert button.findChildren(QtWidgets.QMenu) == []


def test_an_action_triggered_as_the_menu_closes_still_runs(dock_menus):
    """The choice is emitted after the menu hides: it must not find the menu, or its action, already deleted."""
    app, _bubble_menu, dock, button, opened, chosen, _ns = dock_menus
    menu = dock._object_target_menu(button)
    actions = menu.actions()
    namespace = dock_menus[-1]
    namespace['delete_when_closed'](menu)
    menu.show()
    app.processEvents()
    menu.hide()  # aboutToHide: nothing is deleted yet
    assert _alive(menu)
    actions[1].trigger()  # emitted right after the menu hides
    assert chosen == ['similar_objects']
    _settle(app)
    assert not _alive(menu)


def test_the_more_menus_are_deleted_after_use(dock_menus):
    app, _bubble_menu, dock, button, opened, _chosen, _ns = dock_menus
    menu = QtWidgets.QMenu(button)
    menu.addAction('Elevation profile')
    submenu = dock._zone_shape_menu(menu)
    menu.addMenu(submenu)
    dock._popup(button, menu)
    assert opened == [menu]
    _settle(app)
    assert not _alive(menu) and not _alive(submenu)  # the submenu goes with it
