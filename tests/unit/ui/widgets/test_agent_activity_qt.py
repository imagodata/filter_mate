"""The activity animation follows the panel's lifetime, on real Qt widgets."""
import importlib
import os
import re
from pathlib import Path
import sys
import types
from unittest.mock import MagicMock

import pytest

try:
    from PyQt6 import QtCore, QtGui, QtWidgets, QtSvg
except ImportError:
    QtWidgets = pytest.importorskip('PyQt5.QtWidgets')
    from PyQt5 import QtCore, QtGui, QtSvg

ROOT = Path(__file__).resolve().parents[4]
pytestmark = pytest.mark.unit


@pytest.fixture
def activity(monkeypatch):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    for name, module in (('QtCore', QtCore), ('QtGui', QtGui), ('QtWidgets', QtWidgets), ('QtSvg', QtSvg)):
        monkeypatch.setitem(sys.modules, 'qgis.PyQt.' + name, module)
    prefix = '_fm_activity_test'
    for suffix, path in (('', ROOT), ('.ui', ROOT / 'ui'), ('.ui.widgets', ROOT / 'ui/widgets'),
                         ('.ui.styles', ROOT / 'ui/styles')):
        package = types.ModuleType(prefix + suffix)
        package.__path__ = [str(path)]
        monkeypatch.setitem(sys.modules, prefix + suffix, package)
    module = importlib.import_module(prefix + '.ui.widgets.agent_activity')
    parent = QtWidgets.QWidget()
    widget = module.AgentActivityIcon(parent)
    yield app, parent, widget, module
    parent.close()
    app.processEvents()


def _wait(app, ms):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    getattr(loop, 'exec', getattr(loop, 'exec_', None))()


def _wait_until(app, condition, timeout_ms=6000):
    waited = 0
    while not condition() and waited < timeout_ms:
        _wait(app, 50)
        waited += 50
    assert condition()


def test_animation_moves_then_stops_when_hidden_or_idle(activity):
    app, parent, widget, _ = activity
    widget.set_working(True)
    assert not widget.animated  # the parent has not been shown
    parent.show()
    app.processEvents()
    assert widget.animated
    before = widget.grab().toImage()
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(300, loop.quit)
    getattr(loop, 'exec', getattr(loop, 'exec_', None))()
    assert widget.grab().toImage() != before
    parent.hide()
    app.processEvents()
    assert not widget.animated
    parent.show()
    app.processEvents()
    assert widget.animated
    widget.refresh_look(True)
    assert widget.animated
    widget.set_working(False)
    assert not widget.animated and widget.isVisible()
    assert widget.display_phase == 'complete'
    _wait_until(app, lambda: not widget.moving)  # it slows down and fades, then the frames stop
    before = widget.grab().toImage()
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(150, loop.quit)
    getattr(loop, 'exec', getattr(loop, 'exec_', None))()
    assert widget.grab().toImage() == before


def test_indicators_own_separate_renderers(activity):
    app, parent, widget, module = activity
    second = module.AgentActivityIcon(parent)
    parent.show()
    widget.set_working(True)
    app.processEvents()
    assert second._renderer is not widget._renderer
    assert widget.animated and not second.animated


def test_missing_qtsvg_keeps_the_menu_button_visible(activity, monkeypatch):
    app, parent, _, module = activity
    monkeypatch.setitem(sys.modules, 'qgis.PyQt.QtSvg', None)
    widget = module.AgentActivityIcon(parent)
    parent.show()
    widget.set_working(True)
    app.processEvents()
    assert widget._renderer is None and widget.isVisible() and not widget.icon().isNull()


def test_action_phases_change_the_picture_without_restarting_on_each_text_chunk(activity, monkeypatch):
    app, parent, widget, _ = activity
    parent.show()
    widget.set_working(True)
    app.processEvents()
    thinking = widget.grab().toImage()
    load = MagicMock(wraps=widget._renderer.load)
    monkeypatch.setattr(widget._renderer, 'load', load)
    widget.set_phase('working')
    app.processEvents()
    assert widget.grab().toImage() == thinking  # the same instant: the new phase fades in, nothing jumps
    _wait(app, 300)
    assert widget.phase == 'working' and widget.grab().toImage() != thinking
    assert load.call_count == 1
    widget.set_phase('working')
    assert load.call_count == 1
    widget.set_phase('waiting')
    _wait(app, 300)
    assert widget.phase == 'waiting' and widget.animated
    assert widget.grab().toImage() != thinking
    parent.hide()
    parent.show()
    app.processEvents()
    assert widget.phase == 'waiting' and widget.animated
    widget.set_working(False)
    widget.set_working(True)
    assert widget.phase == 'thinking'


def test_user_interactions_are_static_except_live_dictation_and_never_replace_active_work(activity):
    app, parent, widget, _ = activity
    parent.show()
    app.processEvents()
    assert widget.isVisible() and widget.display_phase == 'idle' and not widget.animated
    widget.set_interaction('drafting')
    assert widget.display_phase == 'drafting' and not widget.animated
    widget.set_working(True)
    widget.set_phase('processing')
    assert widget.display_phase == 'processing' and widget.animated
    widget.set_working(False)
    assert widget.display_phase == 'drafting' and not widget.animated
    widget.set_interaction('listening')
    assert widget.display_phase == 'listening' and widget.animated
    parent.hide()
    assert not widget.animated
    parent.show()
    widget.set_interaction('queued')
    assert widget.display_phase == 'queued' and not widget.animated
    assert widget.accessibleName() == 'Agent activity: suggested actions' and 'queued' in widget.accessibleDescription()
    assert 'queued' in widget.toolTip()


def test_all_phases_render_valid_distinct_static_artwork_and_static_states_never_animate(activity):
    app, parent, widget, module = activity
    from qgis.PyQt.QtCore import QByteArray
    parent.show()
    app.processEvents()
    images = []
    for phase in module.AGENT_ACTIVITY_STYLES:
        renderer = QtSvg.QSvgRenderer(QByteArray(module.agent_activity_svg('#2e2e2e', False, phase).encode()))
        assert renderer.isValid() and not renderer.animated(), phase
        image = QtGui.QImage(64, 64, QtGui.QImage.Format.Format_ARGB32)
        image.fill(QtCore.Qt.GlobalColor.transparent)
        painter = QtGui.QPainter(image)
        renderer.render(painter)
        painter.end()
        assert all(image != previous for previous in images), phase
        images.append(image)
        widget.set_working(True)
        widget.set_phase(phase)
        assert widget.animated == (phase not in module.STATIC_AGENT_PHASES), phase


def _durations(document):
    return [float(value) for value in re.findall(r'dur="([0-9.]+)s"', document)]


def test_the_speed_shortens_or_lengthens_the_durations_of_an_animated_document(activity):
    app, parent, widget, module = activity
    base = _durations(module.agent_activity_svg('#2e2e2e', True, 'working'))
    assert len(base) == 2
    fast = _durations(module.agent_activity_svg('#2e2e2e', True, 'working', speed=1.8))
    slow = _durations(module.agent_activity_svg('#2e2e2e', True, 'working', speed=0.6))
    assert fast == [round(value / 1.8, 3) for value in base] and slow == [round(value / 0.6, 3) for value in base]
    assert _durations(module.agent_activity_svg('#2e2e2e', True, 'working', speed=0)) == base  # no speed: as ever


def test_the_still_document_of_the_widget_leaves_the_points_to_the_painter(activity):
    _app, _parent, _widget, module = activity
    moving = [phase for phase, style in module.AGENT_ACTIVITY_STYLES.items() if style[0]]
    assert moving and all(module.AGENT_ACTIVITY_STYLES[phase][2] == 3 for phase in moving)  # three points, each state
    assert all(color for color in module.agent_activity_motion('retry')['points'])  # retry: three, in amber
    with_points = module.agent_activity_svg('#2e2e2e', False, 'working')
    without = module.agent_activity_svg('#2e2e2e', False, 'working', orbit_points=False)
    assert with_points.count('<circle') == without.count('<circle') + 3 and 'animate' not in without


def test_a_new_pace_eases_in_without_reloading_the_picture(activity):
    app, parent, widget, module = activity
    parent.show()
    widget.set_working(True)
    widget.set_phase('working')
    app.processEvents()
    assert widget.speed == 1.0
    loads = []
    real = widget._renderer.load
    widget._renderer.load = lambda data: loads.append(bytes(data)) or real(data)
    _wait(app, 1500)
    before = widget.motion.spin
    widget.set_speed(1.8)
    assert widget.speed == 1.8 and not loads  # the pace is the motion's, never the document's
    assert widget.motion.spin == pytest.approx(before)  # nothing jumps: it speeds up from here
    _wait(app, 150)
    assert before < widget.motion.spin < before * 1.8
    _wait_until(app, lambda: widget.motion.spin > before * 1.8 * 0.97)
    widget.set_speed(None)
    assert widget.speed == 1.0 and not loads


def _motion(module):
    return module.ActivityMotion()


def test_the_motion_carries_on_across_phases_and_eases_every_change(activity):
    _app, _parent, _widget, module = activity
    motion = _motion(module)
    motion.aim('working', True, 1.0, '#2e2e2e')
    motion.settle()
    assert motion.spin == 0.0
    motion.step(0.05)
    assert 0.0 < motion.spin < module.agent_activity_motion('working')['spin'] / 2  # it speeds up, no jump
    for _ in range(100):
        motion.step(0.016)
    angle, breath = motion.angle, motion.breath
    motion.aim('searching', True, 1.0, '#2e2e2e')  # another phase, turning the other way
    motion.step(0.016)
    assert abs(motion.angle - angle) < 10 and abs(motion.breath - breath) < 0.05  # no restart from zero
    assert motion.spin > 0  # it slows down before it turns back
    for _ in range(300):
        motion.step(0.016)
    assert motion.spin == pytest.approx(module.agent_activity_motion('searching')['spin'], rel=0.01)
    assert [round(slot['alpha'], 2) for slot in motion.slots] == [1.0, 1.0, 1.0]  # every moving state has three points
    motion.aim('complete', False, 1.0, '#2e2e2e')
    assert not motion.settled
    for _ in range(400):
        motion.step(0.016)
    assert motion.settled and motion.ring < 0.01 and all(slot['alpha'] < 0.01 for slot in motion.slots)


def test_the_motion_does_not_depend_on_the_frame_rate(activity):
    _app, _parent, _widget, module = activity
    coarse, fine = _motion(module), _motion(module)
    for motion in (coarse, fine):
        motion.aim('thinking', True, 1.0, '#2e2e2e')
        motion.settle()
    for _ in range(30):
        coarse.step(1 / 30)
    for _ in range(60):
        fine.step(1 / 60)
    assert coarse.spin == pytest.approx(fine.spin, rel=1e-6)
    assert coarse.angle == pytest.approx(fine.angle, abs=0.5)


def test_the_menu_of_the_mark_is_a_bubble_whose_header_is_no_action(activity):
    app, parent, widget, _ = activity
    bubble_module = importlib.import_module('_fm_activity_test.ui.widgets.bubble_menu')
    parent.resize(300, 200)
    parent.show()
    menu = bubble_module.BubbleMenu(widget)
    menu.setObjectName('menu_agent_activity')
    for text in ('One', 'Two'):
        menu.addAction(text)
    plain = menu.sizeHint().height()
    menu.set_header('Thinking', '#3884d4')
    assert [action.text() for action in menu.actions()] == ['One', 'Two']  # the header is painted, not an action
    assert menu.sizeHint().height() > plain
    menu.open_from(widget)
    app.processEvents()
    assert menu.isVisible() and menu.styleSheet().startswith('QMenu#menu_agent_activity')
    up = menu.sizeHint().height()
    menu.tail_up = False
    menu._apply_sheet()
    assert menu.sizeHint().height() == up  # the tail changes side, not the size: a style sheet would pad both ends
    assert menu.bubble_path().boundingRect().bottom() > menu.height() - bubble_module.SHADOW - 1
    menu.hide()


def test_the_center_grows_smoothly_under_the_pointer_without_a_new_picture(activity):
    app, parent, widget, module = activity
    parent.show()
    app.processEvents()
    # Qt6 offscreen shows the window under its pointer, and the mark is then grown already: start from rest.
    widget.leaveEvent(QtCore.QEvent(QtCore.QEvent.Type.Leave))
    _wait_until(app, lambda: not widget.moving)
    rest = widget.grab().toImage()
    loads = []
    real = widget._renderer.load
    widget._renderer.load = lambda data: loads.append(1) or real(data)
    at = QtCore.QPointF(1, 1)
    widget.enterEvent(QtGui.QEnterEvent(at, at, at))  # Qt6 takes no plain QEvent here
    assert widget._hover == 0.0 and widget.moving  # it starts from where it is
    _wait(app, 40)
    assert 0.0 < widget._hover < 1.0
    _wait_until(app, lambda: not widget.moving)  # idle: the frames stop once it is grown
    assert widget._hover == 1.0 and not loads
    grown = widget.grab().toImage()
    assert grown != rest
    widget.leaveEvent(QtCore.QEvent(QtCore.QEvent.Type.Leave))
    _wait_until(app, lambda: not widget.moving)
    assert widget._hover == 0.0 and widget.grab().toImage() == rest and not loads


def test_the_still_network_and_its_center_make_the_whole_mark(activity):
    _app, _parent, _widget, module = activity
    network = module.agent_activity_svg('#2e2e2e', False, 'editing', orbit_points=False, center=False)
    center = module.agent_activity_center_svg('#2e2e2e', 'editing')
    assert 'r="3.1"' not in network and 'r="3.1"' in center and '#ba7b1e' in center


def test_no_frame_is_painted_in_a_minimised_window(activity):
    """isVisible stays true in a minimised window: the mark of a long request painted 60 frames a second there."""
    app, parent, widget, _ = activity
    parent.show()
    app.processEvents()
    widget.set_working(True)
    assert widget.moving
    parent.showMinimized()
    app.processEvents()
    _wait_until(app, lambda: not widget.moving, 2000)
    parent.showNormal()
    app.processEvents()
    widget.repaint()  # what the window coming back asks of it
    _wait_until(app, lambda: widget.moving, 2000)
    widget.set_working(False)
