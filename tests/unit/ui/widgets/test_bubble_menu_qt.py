"""Where a bubble menu ends up once dressed (``ui/widgets/bubble_menu.py``), on real Qt widgets, offscreen."""
import importlib
import os
import sys
import types
from pathlib import Path

import pytest

try:
    from PyQt6 import QtCore, QtGui, QtWidgets
except ImportError:
    QtWidgets = pytest.importorskip('PyQt5.QtWidgets')
    from PyQt5 import QtCore, QtGui

ROOT = Path(__file__).resolve().parents[4]
pytestmark = pytest.mark.unit


@pytest.fixture
def bubbles(monkeypatch):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    for name, module in (('QtCore', QtCore), ('QtGui', QtGui), ('QtWidgets', QtWidgets)):
        monkeypatch.setitem(sys.modules, 'qgis.PyQt.' + name, module)
    prefix = '_fm_bubble_test'
    for suffix, path in (('', ROOT), ('.ui', ROOT / 'ui'), ('.ui.widgets', ROOT / 'ui/widgets'),
                         ('.ui.styles', ROOT / 'ui/styles')):
        package = types.ModuleType(prefix + suffix)
        package.__path__ = [str(path)]
        monkeypatch.setitem(sys.modules, prefix + suffix, package)
    module = importlib.import_module(prefix + '.ui.widgets.bubble_menu')
    yield app, module
    for widget in app.topLevelWidgets():
        widget.close()
    app.processEvents()


def _menu(module, anchor, pointer, monkeypatch):
    menu = QtWidgets.QMenu()
    for text in ('Pin the current state', 'Remove the pin', 'Horizontal line'):
        menu.addAction(text)
    monkeypatch.setattr(module.QCursor, 'pos', staticmethod(lambda: QtCore.QPoint(*pointer)))
    module.bubble(menu, anchor)
    return menu


def _shown_at(app, menu, x, y):
    menu.popup(QtCore.QPoint(x, y))
    app.processEvents()
    return menu.geometry()


def test_a_menu_opened_elsewhere_than_at_the_pointer_stays_where_it_was_put(bubbles, monkeypatch):
    """The Menu key, Shift+F10 or a point given to popup: the menu was brought up to the mouse, 256 px away from the
    row it is the menu of (audit of 2026-11-30)."""
    app, module = bubbles
    menu = _menu(module, module.CURSOR, (300, 150), monkeypatch)
    frame = _shown_at(app, menu, 250, 400)
    assert (frame.x(), frame.y()) == (250, 400)
    assert not module.look_of(menu).tail_shown


def test_a_menu_opened_at_the_pointer_points_at_it(bubbles, monkeypatch):
    app, module = bubbles
    menu = _menu(module, module.CURSOR, (300, 300), monkeypatch)
    frame = _shown_at(app, menu, 300, 300)
    look = module.look_of(menu)
    assert look.tail_shown and look.tail_up
    assert abs(frame.x() + look.tail_x - 300) <= 1  # the tip of the tail on the pointer


def test_a_bubble_stays_on_the_screen_near_its_edges(bubbles, monkeypatch):
    """The move that keeps the tail off a rounded corner ignored the screen: 6 px of the bubble were cut at an edge."""
    app, module = bubbles
    area = app.primaryScreen().availableGeometry()
    for x in (area.left() + 2, area.right() - 2):
        menu = _menu(module, module.CURSOR, (x, 300), monkeypatch)
        frame = _shown_at(app, menu, x, 300)
        look = module.look_of(menu)
        assert frame.left() + module.SHADOW >= area.left(), (x, frame)
        assert frame.right() - module.SHADOW <= area.right(), (x, frame)
        low = module.SHADOW + look.radius + module.TAIL_HALF
        assert not look.tail_shown or low <= look.tail_x <= frame.width() - low  # never on a rounded corner
        menu.close()


def _header_pixels(menu, color):
    """The columns of the picture of the menu that hold the pixels of ``color`` (the dot of the header), and its width."""
    image = menu.grab().toImage()
    target = QtGui.QColor(color).rgb()
    columns = [x for x in range(image.width()) for y in range(image.height()) if image.pixelColor(x, y).rgb() == target
               and image.pixelColor(x, y).alpha() == 255]
    return columns, image.width()


@pytest.mark.parametrize('rtl', [False, True])
def test_the_header_of_the_mark_follows_the_direction_of_the_rows(bubbles, rtl):
    """Under a right-to-left language the rows start on the right: the dot and the text of the header lead them there,
    not on the left (audit of 2026-11-30)."""
    app, module = bubbles
    menu = module.BubbleMenu()
    menu.set_header('Working', '#ff0001')
    menu.addAction('Stop')
    menu.addAction('Step by step')
    menu.setLayoutDirection(QtCore.Qt.LayoutDirection.RightToLeft if rtl else QtCore.Qt.LayoutDirection.LeftToRight)
    menu.show()
    app.processEvents()
    columns, width = _header_pixels(menu, '#ff0001')
    assert columns, 'the dot of the header is painted'
    centre = sum(columns) / len(columns)
    assert (centre > width / 2) is rtl
    menu.hide()
