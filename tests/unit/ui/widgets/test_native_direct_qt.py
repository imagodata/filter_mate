"""« Filter directly » in EXPLORING and FILTERING (ui/controllers/native_direct.py): a choice made in EXPLORING filters
after a pause, by the path of the button, one task at a time. The whole way in QGIS is
tests/qgis_headless/check_native_direct.py."""
import importlib
import sys
import types
from types import SimpleNamespace

import pytest

from .test_module_tab_qt import _APP, PKG, QtCore, QtWidgets, real_qt  # noqa: F401 - real_qt is a fixture

pytestmark = pytest.mark.unit


class Layer:
    def __init__(self, name):
        self._id = name

    def id(self):
        return self._id


class Card(QtCore.QObject):
    used = QtCore.pyqtSignal()

    def __init__(self):
        super().__init__()
        self.covered = False

    def _covered(self):
        return self.covered


class Native(QtCore.QObject):
    """The duo of the dock: what EXPLORING chose (``picked``), the choices the layers hold (``held``)."""

    def __init__(self, band):
        super().__init__()
        self.choice, self.joined, self._launched = Card(), True, None
        self.picked, self.held = ["Centre"], set()
        self._extras = SimpleNamespace(_strip=band, _vector_choice=lambda: (
            "single_selection", list(self.picked), len(self.picked), "", "Quartiers"))

    def extras(self):
        return self._extras

    def choice_key(self, group, names, expression):
        return ("Q", group, tuple(names), expression)

    def kept(self, choice, alone=False):
        return choice in self.held


class Band(QtWidgets.QWidget):
    def state(self):
        return str(self.property("fm_state") or "")


class Dock(QtWidgets.QWidget):
    def __init__(self, layer):
        super().__init__()
        self.current_layer, self.widgets_initialized = layer, True
        self.filter_mate_app = SimpleNamespace(_initializing_project=False, _loading_new_project=False)
        self._filtering_in_progress = self._plugin_busy = False
        self._pending_remote_filter = None
        self.active = None  # the panel of widgets that has the bar
        self._fm_modules = SimpleNamespace(working=lambda: False, active_id=lambda: self.active)
        self.pushButton_action_filter = QtWidgets.QPushButton(self)
        self.launched, self.looked = [], 0

    def launchTaskEvent(self, state, task_name):
        self.launched.append((state, task_name))

    def select_tabTools_index(self):
        self.looked += 1
        self.pushButton_action_filter.setEnabled(True)


class Project(QtCore.QObject):
    cleared = QtCore.pyqtSignal()
    readProject = QtCore.pyqtSignal()


@pytest.fixture
def scene(real_qt, monkeypatch):  # noqa: F811
    direct = importlib.import_module(PKG + ".ui.controllers.native_direct")  # with the Qt of the tests
    vector = type("Vector", (Layer,), {})
    monkeypatch.setattr(direct, "QgsVectorLayer", vector)
    project = Project()
    monkeypatch.setattr(direct, "QgsProject", SimpleNamespace(instance=lambda: project))
    option, busy, popup = [True], [""], [None]
    monkeypatch.setattr(direct.store, "direct", lambda project=None: option[0])
    operations = types.ModuleType(PKG + ".adapters.public_api.operations")
    operations.busy_reason = lambda: busy[0]
    public_api = types.ModuleType(PKG + ".adapters.public_api")
    public_api.operations = operations
    monkeypatch.setitem(sys.modules, public_api.__name__, public_api)
    monkeypatch.setitem(sys.modules, operations.__name__, operations)
    monkeypatch.setattr(direct, "QApplication", SimpleNamespace(activePopupWidget=lambda: popup[0],
                                                                activeModalWidget=lambda: None))
    clock = [100.0]
    monkeypatch.setattr(direct, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    band = Band()
    band.setProperty("fm_state", "chosen")
    dock = Dock(vector("Q"))
    native = Native(band)
    made = direct.NativeDirect(dock, native)

    def fire():
        """The pause is over."""
        assert made._timer.isActive()
        made._timer.stop()
        made._apply()
        return dock.launched
    yield SimpleNamespace(direct=direct, made=made, dock=dock, native=native, band=band, project=project, fire=fire,
                          option=option, busy=busy, popup=popup, clock=clock, vector=vector)
    made._forget()
    for widget in (dock, band):
        widget.deleteLater()
    _APP.processEvents()


def test_a_choice_made_in_exploring_filters_after_the_pause_as_the_button(scene):
    scene.native.choice.used.emit()
    assert scene.made._timer.interval() == 400 and not scene.dock.launched  # after the pause, not at the gesture
    scene.native.choice.used.emit()  # several gestures in a row: one filter
    assert scene.fire() == [(False, "filter")]
    assert not scene.made._timer.isActive()


def test_nothing_filters_without_a_gesture_in_exploring(scene):
    """At the opening of a project, after a filter and at a change of layer, EXPLORING reads its lists again and falls
    on a feature nobody chose: no ``used``, no filter."""
    scene.band.setProperty("fm_state", "kept")
    scene.band.setProperty("fm_state", "chosen")
    _APP.processEvents()
    assert not scene.made._timer.isActive() and not scene.dock.launched
    scene.native.choice.used.emit()
    scene.project.readProject.emit()  # another project read meanwhile: nothing asked of the one before
    assert not scene.made._timer.isActive()
    scene.native.choice.used.emit()
    scene.project.cleared.emit()
    assert not scene.made._timer.isActive() and not scene.dock.launched


def test_a_choice_made_in_another_layer_than_the_gesture_does_not_filter(scene):
    scene.native.choice.used.emit()
    scene.dock.current_layer = scene.vector("other")
    assert scene.fire() == [] and not scene.made._timer.isActive()


@pytest.mark.parametrize("why", ["off", "apart", "edited", "raster", "covered", "panel", "starting", "loading"])
def test_nothing_filters_by_itself_when_it_does_not_apply(scene, why):
    dock = scene.dock
    if why == "off":
        scene.option[0] = False
    elif why == "apart":  # the rails, the stacked headers, EXPLORING and FILTERING apart
        scene.native.joined = False
    elif why == "edited":
        dock._fm_layout_editor = SimpleNamespace(editing=True, _context=None)
    elif why == "raster":
        dock.current_layer = Layer("R")
    elif why == "covered":  # the groups of a raster or of a point cloud
        scene.native.choice.covered = True
    elif why == "panel":  # the bar serves a panel of widgets: Filter would be its own
        dock.active = "m1"
    elif why == "starting":
        dock.widgets_initialized = False
    else:
        dock.filter_mate_app._loading_new_project = True
    scene.native.choice.used.emit()
    assert not scene.made._timer.isActive() and not dock.launched
    scene.band.setProperty("fm_state", "kept")
    assert not scene.made.idle()  # Filter as the dock has it


def test_switched_off_during_the_pause_nothing_filters(scene):
    scene.native.choice.used.emit()
    scene.option[0] = False
    assert scene.fire() == [] and not scene.made._timer.isActive()


def test_an_emptied_choice_does_not_filter_and_unfilter_stays_the_gesture_for_it(scene):
    scene.native.picked = []
    scene.native.choice.used.emit()
    assert scene.fire() == [] and scene.made._timer.isActive()  # the list may not be read yet: looked at again
    scene.clock[0] += 2
    assert scene.fire() == [] and not scene.made._timer.isActive()


def test_the_choice_the_layers_hold_does_not_filter_again(scene):
    scene.native.held = {("Q", "single_selection", ("Centre",), "")}
    scene.native.choice.used.emit()
    scene.clock[0] += 2
    assert scene.fire() == [] and not scene.made._timer.isActive()


def test_a_choice_read_late_is_filtered_once_it_comes(scene):
    scene.native.picked = []
    scene.native.choice.used.emit()
    assert scene.fire() == []
    scene.native.picked = ["Port"]  # a list read in the background
    assert scene.fire() == [(False, "filter")]


def test_a_list_open_waits_until_it_is_closed(scene):
    scene.popup[0] = object()  # the list of several features, the expression builder
    scene.native.choice.used.emit()
    scene.clock[0] += 5
    assert scene.fire() == [] and scene.made._timer.isActive()
    scene.popup[0] = None
    assert scene.fire() == [(False, "filter")]


@pytest.mark.parametrize("busy", ["launched", "filtering", "panel", "operation"])
def test_one_task_at_a_time_the_last_choice_is_filtered_once_it_is_over(scene, busy):
    dock, native = scene.dock, scene.native
    if busy == "launched":  # Filter clicked, the band has not taken it yet
        native._launched = ("before",)
    elif busy == "filtering":
        dock._filtering_in_progress = True
    elif busy == "panel":
        dock._fm_modules.working = lambda: True
    else:
        scene.busy[0] = "FilterMate is already running"
    native.choice.used.emit()
    native.picked = ["Port"]
    native.choice.used.emit()  # the last gesture is the one taken
    assert scene.fire() == [] and scene.made._timer.isActive()
    scene.clock[0] += 10
    assert scene.fire() == []  # still under way: waits, however long
    native._launched, dock._filtering_in_progress, scene.busy[0] = None, False, ""
    dock._fm_modules.working = lambda: False
    assert scene.fire() == [(False, "filter")]  # once
    assert not scene.made._timer.isActive()


def test_a_choice_made_during_a_task_is_not_filtered_when_the_lists_fell_on_another(scene):
    native = scene.native
    native._launched = ("before",)
    native.picked = ["Port"]
    native.choice.used.emit()
    assert scene.fire() == []
    native._launched, native.picked = None, ["Gare"]  # read again after the filter
    assert scene.fire() == [] and not scene.made._timer.isActive()


def test_a_choice_made_during_a_task_that_already_filtered_it_is_not_filtered_twice(scene):
    native = scene.native
    native._launched = ("before",)
    native.choice.used.emit()
    assert scene.fire() == []
    native._launched, native.held = None, {("Q", "single_selection", ("Centre",), "")}
    assert scene.fire() == [] and not scene.made._timer.isActive()


def test_filter_of_the_bar_is_off_while_the_band_says_nothing_waits(scene):
    """The mockup: nothing to validate, Filter is off with the tooltip of the panels; on again for a choice that
    waits. Undo, Redo, Compare and Unfilter are not touched here."""
    dock, band, made = scene.dock, scene.band, scene.made
    button = dock.pushButton_action_filter
    made.sync_filter()
    assert button.isEnabled() and not made.idle() and dock.looked == 0  # a choice waits: as the dock has it
    band.setProperty("fm_state", "kept")  # the band drawn again after the filter
    _APP.processEvents()
    assert made.idle() and not button.isEnabled()
    made.sync_filter()
    assert not button.isEnabled() and dock.looked == 0
    band.setProperty("fm_state", "chosen")
    _APP.processEvents()
    assert button.isEnabled() and dock.looked == 1  # the dock says again what Filter does
    band.setProperty("fm_state", "rest")  # nothing chosen
    _APP.processEvents()
    assert not button.isEnabled()
    scene.option[0] = False
    made.sync_filter()
    assert button.isEnabled() and not made.idle() and dock.looked == 2


def test_filter_is_not_turned_on_by_it_when_the_dock_turned_it_off(scene):
    dock, made = scene.dock, scene.made
    dock.pushButton_action_filter.setEnabled(False)  # FILTERING closed, a task: the dock's own reasons
    scene.band.setProperty("fm_state", "chosen")
    made.sync_filter()
    assert not dock.pushButton_action_filter.isEnabled() and dock.looked == 0
