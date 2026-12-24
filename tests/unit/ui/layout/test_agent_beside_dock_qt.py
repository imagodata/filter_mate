"""Separate panels in a column too short for three panels: AGENT, left beside the dock for want of height, goes with
FILTERING each time, not only the first; a place the user chose is kept (section_panels._share_when_short).
Real docks, offscreen."""
import importlib
import os
import sys
import types
from pathlib import Path

import pytest

BINDING = os.environ.get("FILTERMATE_TEST_QT_BINDING", "PyQt5")
QtWidgets = pytest.importorskip(BINDING + ".QtWidgets")
QtCore = importlib.import_module(BINDING + ".QtCore")
QtGui = importlib.import_module(BINDING + ".QtGui")
Qt = QtCore.Qt
QDockWidget, QMainWindow, QWidget = QtWidgets.QDockWidget, QtWidgets.QMainWindow, QtWidgets.QWidget
ROOT = Path(__file__).resolve().parents[4]
PACKAGE = "filter_mate_agent_beside"
RIGHT, LEFT = Qt.DockWidgetArea.RightDockWidgetArea, Qt.DockWidgetArea.LeftDockWidgetArea


class Settings:
    held = {}

    def value(self, key, default=None, **_options):
        return self.held.get(key, default)

    def setValue(self, key, value):  # noqa: N802 - Qt name
        self.held[key] = value

    def remove(self, key):
        self.held.pop(key, None)


@pytest.fixture
def section_panels(monkeypatch):
    core = types.ModuleType("qgis.PyQt.QtCore")
    core.__dict__.update({name: getattr(QtCore, name) for name in dir(QtCore) if not name.startswith("__")})
    core.QSettings = Settings
    for name, module in (("qgis", types.ModuleType("qgis")), ("qgis.PyQt", types.ModuleType("qgis.PyQt")),
                         ("qgis.PyQt.QtCore", core), ("qgis.PyQt.QtGui", QtGui), ("qgis.PyQt.QtWidgets", QtWidgets)):
        monkeypatch.setitem(sys.modules, name, module)
    for suffix in ("", ".ui", ".ui.layout"):  # their __init__ not run
        package = types.ModuleType(PACKAGE + suffix)
        package.__path__ = [str(ROOT.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(ROOT)]
        monkeypatch.setitem(sys.modules, package.__name__, package)
    monkeypatch.setattr(Settings, "held", {})
    yield importlib.import_module(PACKAGE + ".ui.layout.section_panels")
    for name in [name for name in sys.modules if name.startswith(PACKAGE + ".ui.layout.")]:
        del sys.modules[name]


@pytest.fixture
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def dock_of(window, *members):
    dock = QDockWidget("-".join(members) or "dock", window)
    dock.setObjectName(dock.windowTitle())
    dock.setWidget(QWidget())
    dock.members = list(members)
    return dock


@pytest.fixture
def scene(app, section_panels, monkeypatch):
    """The dock with FILTERING under it, AGENT beside them, on a window of 700 pixels."""
    window = QMainWindow()
    window.setCentralWidget(QWidget())
    window.resize(1400, 700)
    dock, rows, agent = dock_of(window), dock_of(window, "filtering"), dock_of(window, "agent")
    window.addDockWidget(RIGHT, dock)
    window.splitDockWidget(dock, agent, Qt.Orientation.Horizontal)  # AGENT leaves first
    window.splitDockWidget(dock, rows, Qt.Orientation.Vertical)
    window.show()
    app.processEvents()
    panels = section_panels.SectionPanels.__new__(section_panels.SectionPanels)
    panels._dock, panels._window, panels._panels = dock, window, [rows, agent]
    panels._home = {"filtering": rows, "agent": agent}
    moves = []
    monkeypatch.setattr(panels, "_main_window", lambda: window, raising=False)
    monkeypatch.setattr(panels, "in_window", lambda _key: False, raising=False)
    monkeypatch.setattr(panels, "move", lambda key, panel, front=True: moves.append((key, panel)) or True, raising=False)
    monkeypatch.setattr(panels, "_column", lambda _window, panel: [
        one for one in (dock, rows, agent) if one.x() < panel.x() + panel.width() and panel.x() < one.x() + one.width()
    ], raising=False)
    panels.moves = moves
    yield panels, window, rows, agent, app
    window.close()
    window.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def test_agent_left_beside_for_want_of_height_goes_with_filtering_each_time(scene, section_panels):
    panels, _window, rows, agent, _app = scene
    assert agent not in panels._column(_window, rows)
    section_panels._agent_beside(True)
    assert panels.stack_short() and panels.moves == [("agent", rows)]
    # QGIS keeps the place: taken out again, AGENT comes back beside, and goes with FILTERING again
    assert section_panels._agent_beside()
    assert panels.stack_short() and len(panels.moves) == 2


def test_agent_the_user_put_beside_stays_there(scene):
    panels, *_rest = scene
    assert not panels.stack_short() and panels.moves == []


def test_agent_on_the_other_side_stays_there_and_is_no_longer_beside(scene, section_panels):
    panels, window, _rows, agent, app = scene
    section_panels._agent_beside(True)
    window.addDockWidget(LEFT, agent)
    app.processEvents()
    assert not panels.stack_short() and panels.moves == []
    panels._put_elsewhere(agent)
    assert not section_panels._agent_beside()


def test_agent_floating_is_no_longer_beside(scene, section_panels):
    panels, _window, _rows, agent, _app = scene
    section_panels._agent_beside(True)
    panels._put_elsewhere(agent)
    assert section_panels._agent_beside()  # still where it was
    agent.setFloating(True)
    panels._put_elsewhere(agent)
    assert not section_panels._agent_beside()


def test_agent_beside_goes_under_them_when_the_column_has_the_height(scene, section_panels, monkeypatch):
    panels, window, rows, agent, app = scene
    monkeypatch.setattr(section_panels, "stack_fits", lambda _room, _needs: True)
    section_panels._agent_beside(True)
    assert not panels.stack_short() and panels.moves == []
    app.processEvents()
    assert agent in panels._column(window, rows) and agent.y() > rows.y()
    assert not section_panels._agent_beside()
