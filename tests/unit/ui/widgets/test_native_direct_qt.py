"""« Filter directly » in EXPLORING and FILTERING (ui/controllers/native_direct.py): a choice made in EXPLORING filters
after a pause, by the path of the button, one task at a time, when the gestures changed it. The whole way in QGIS is
tests/qgis_headless/check_native_direct.py."""
import importlib
import sys
import types
from types import SimpleNamespace

import pytest

from .test_module_tab_qt import _APP, PKG, QtCore, QtWidgets, real_qt  # noqa: F401 - real_qt is a fixture

pytestmark = pytest.mark.unit
QtGui = importlib.import_module(QtCore.__name__.replace("QtCore", "QtGui"))
TYPED = "custom_selection"


class Layer:
    def __init__(self, name):
        self._id = name

    def id(self):
        return self._id


class Card(QtCore.QObject):
    used = QtCore.pyqtSignal()
    switched = QtCore.pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.covered = False

    def _covered(self):
        return self.covered


class Native(QtCore.QObject):
    """The duo of the dock: what EXPLORING chose (``picked``, ``typed`` in the group of the expression), the word of
    FILTERING (``way``), the choices the layers hold (``held``)."""

    def __init__(self, band, dock):
        super().__init__()
        self.choice, self.joined, self._launched = Card(), True, None
        self.picked, self.typed, self.way, self.held = ["Centre"], "", "replace", set()
        self._extras = SimpleNamespace(_strip=band, _chosen_keys=(), _vector_choice=lambda: (
            dock.current_exploring_groupbox, [] if dock.current_exploring_groupbox == TYPED else list(self.picked),
            len(self.picked), self.typed if dock.current_exploring_groupbox == TYPED else "", "Quartiers"))

    def extras(self):
        return self._extras

    def choice_key(self, group, names, expression, ids=()):
        return ("Q", group, tuple(names), expression, self.way)

    def key(self, *names, group="single_selection", expression=""):
        return self.choice_key(group, names, expression)

    def kept(self, choice, alone=False):
        return choice in self.held


class Band(QtWidgets.QWidget):
    def state(self):
        return str(self.property("fm_state") or "")


class Field(QtWidgets.QWidget):
    """The field of the expression (QgsFieldExpressionWidget): the expressions it was given (``kept``)."""

    def __init__(self, parent):
        super().__init__(parent)
        self.kept = []

    def setExpression(self, text):  # noqa: N802 - QGIS name
        self.kept.append(text)


class Dock(QtWidgets.QWidget):
    launchingTask = QtCore.pyqtSignal(str)

    def __init__(self, layer):
        super().__init__()
        self.current_layer, self.widgets_initialized, self.shown = layer, True, True
        self.current_exploring_groupbox = "single_selection"
        self.filter_mate_app = SimpleNamespace(_initializing_project=False, _loading_new_project=False)
        self._filtering_in_progress = self._plugin_busy = False
        self._pending_remote_filter = None
        self.active, self.opened = None, []  # the panel of widgets that has the bar; the sections given it
        self._fm_modules = SimpleNamespace(working=lambda: False, active_id=lambda: self.active,
                                           section_opened=self._section_opened)
        self.pushButton_action_filter = QtWidgets.QPushButton(self)
        self.mFeaturePickerWidget_exploring_single_selection = QtWidgets.QWidget(self)
        self.line = QtWidgets.QComboBox(self.mFeaturePickerWidget_exploring_single_selection)
        self.line.addItems(["Centre", "Port", "Gare"])
        self.mFieldExpressionWidget_exploring_custom_selection = Field(self)
        self.field = QtWidgets.QComboBox(self.mFieldExpressionWidget_exploring_custom_selection)
        self.field.setEditable(True)
        self.builder = QtWidgets.QToolButton(self.mFieldExpressionWidget_exploring_custom_selection)
        self.launched, self.filtering_active = [], True

    def isVisible(self):  # noqa: N802 - Qt name
        return self.shown

    def section_active(self, key):
        return key == "filtering" and self.filtering_active

    def _section_opened(self, key):
        self.opened.append(key)
        self.active = None

    def launchTaskEvent(self, state, task_name):
        self.launched.append((state, task_name))


class Project(QtCore.QObject):
    cleared = QtCore.pyqtSignal()
    readProject = QtCore.pyqtSignal()


class Expression:
    """QGIS reads an expression that does not end on an operator, an opening bracket or a comma."""

    def __init__(self, text):
        self.text = text

    def hasParserError(self):  # noqa: N802 - QGIS name
        return self.text.rstrip().endswith((">", "(", ","))


@pytest.fixture
def scene(real_qt, monkeypatch):  # noqa: F811
    direct = importlib.import_module(PKG + ".ui.controllers.native_direct")  # with the Qt of the tests
    vector = type("Vector", (Layer,), {})
    monkeypatch.setattr(direct, "QgsVectorLayer", vector)
    monkeypatch.setattr(direct, "QgsExpression", Expression)
    project = Project()
    monkeypatch.setattr(direct, "QgsProject", SimpleNamespace(instance=lambda: project))
    option, busy, popup, modal = [True], [""], [None], [None]
    buttons = [QtCore.Qt.MouseButton.NoButton]
    monkeypatch.setattr(direct.store, "direct", lambda project=None: option[0])
    operations = types.ModuleType(PKG + ".adapters.public_api.operations")
    operations.busy_reason = lambda: busy[0]
    public_api = types.ModuleType(PKG + ".adapters.public_api")
    public_api.operations = operations
    monkeypatch.setitem(sys.modules, public_api.__name__, public_api)
    monkeypatch.setitem(sys.modules, operations.__name__, operations)
    monkeypatch.setattr(direct, "QApplication", SimpleNamespace(
        activePopupWidget=lambda: popup[0], activeModalWidget=lambda: modal[0], mouseButtons=lambda: buttons[0]))
    band = Band()
    band.setProperty("fm_state", "chosen")
    dock = Dock(vector("Q"))
    native = Native(band, dock)
    keeper = importlib.import_module(PKG + ".ui.widgets.expression_enter")
    keeper.keep_typed_on_enter(dock.mFieldExpressionWidget_exploring_custom_selection)  # as the dock: before it
    made = direct.NativeDirect(dock, native)

    def fire():
        """The pause is over."""
        assert made._timer.isActive()
        made._timer.stop()
        made._apply()
        return dock.launched

    def choose(*names):
        """A gesture in a list of EXPLORING: told before the lists change."""
        native.choice.used.emit()
        native.picked = list(names)

    yield SimpleNamespace(direct=direct, made=made, dock=dock, native=native, band=band, project=project, fire=fire,
                          choose=choose, option=option, busy=busy, popup=popup, modal=modal, buttons=buttons,
                          vector=vector)
    made.retire()
    for widget in (dock, band):
        widget.deleteLater()
    _APP.processEvents()


def test_a_choice_made_in_exploring_filters_after_the_pause_as_the_button(scene):
    scene.choose("Port")
    assert scene.made._timer.interval() == 400 and not scene.dock.launched  # after the pause, not at the gesture
    scene.choose("Gare")  # several gestures in a row: one filter
    assert scene.fire() == [(False, "filter")]
    assert not scene.made._timer.isActive()


def test_nothing_filters_without_a_gesture_in_exploring(scene):
    """At the opening of a project, after a filter and at a change of layer, EXPLORING reads its lists again and falls
    on a feature nobody chose: no ``used``, no filter."""
    scene.band.setProperty("fm_state", "kept")
    scene.band.setProperty("fm_state", "chosen")
    _APP.processEvents()
    assert not scene.made._timer.isActive() and not scene.dock.launched
    scene.choose("Port")
    scene.project.readProject.emit()  # another project read meanwhile: nothing asked of the one before
    assert not scene.made._timer.isActive()
    scene.choose("Gare")
    scene.project.cleared.emit()
    assert not scene.made._timer.isActive() and not scene.dock.launched


def test_a_choice_made_in_another_layer_than_the_gesture_does_not_filter(scene):
    scene.choose("Port")
    scene.dock.current_layer = scene.vector("other")
    assert scene.fire() == [] and not scene.made._timer.isActive()


def test_gestures_in_another_layer_are_not_compared_with_this_one(scene):
    scene.choose("Port")
    scene.made._timer.stop()  # the layer changes before the pause is over
    scene.dock.current_layer = scene.vector("other")
    scene.native.choice.used.emit()  # nothing changed in this layer
    assert scene.fire() == []


@pytest.mark.parametrize("why", ["off", "apart", "edited", "raster", "covered", "hidden", "starting", "loading"])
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
    elif why == "hidden":  # the dock closed or behind another one
        dock.shown = False
    elif why == "starting":
        dock.widgets_initialized = False
    else:
        dock.filter_mate_app._loading_new_project = True
    scene.choose("Port")
    assert not scene.made._timer.isActive() and not dock.launched and dock.opened == []
    scene.band.setProperty("fm_state", "kept")
    assert not scene.made.idle()  # Filter as the dock has it


def test_a_gesture_in_exploring_takes_the_bar_from_a_panel_of_widgets(scene):
    """A panel shown apart keeps the bar until it is clicked: a choice in EXPLORING gives it to EXPLORING and
    FILTERING, and filters there."""
    scene.dock.active = "m1"
    scene.band.setProperty("fm_state", "kept")
    assert not scene.made.idle()  # the bar is the panel's: Filter is its own
    scene.choose("Port")
    assert scene.dock.opened == ["filtering"] and scene.dock.active is None
    assert scene.fire() == [(False, "filter")]


def test_a_panel_that_takes_the_bar_during_the_pause_keeps_its_filter(scene):
    scene.choose("Port")
    scene.dock.active = "m1"  # clicked in the panel meanwhile
    assert scene.fire() == [] and not scene.made._timer.isActive()


def test_switched_off_during_the_pause_nothing_filters(scene):
    scene.choose("Port")
    scene.option[0] = False
    assert scene.fire() == [] and not scene.made._timer.isActive()


def test_an_emptied_choice_does_not_filter_and_unfilter_stays_the_gesture_for_it(scene):
    scene.choose()
    assert scene.fire() == [] and not scene.made._timer.isActive()  # decided once: nothing looked at later


def test_the_choice_the_layers_hold_does_not_filter_again(scene):
    scene.native.held = {scene.native.key("Port")}
    scene.choose("Port")
    assert scene.fire() == [] and not scene.made._timer.isActive()


def test_a_gesture_that_changed_nothing_does_not_filter_after_undo(scene):
    """The arrows there and back, a feature checked and unchecked: after Undo or Unfilter (nothing held), the choice
    is the one before the gestures. Filter is on for it, and stays the gesture."""
    native = scene.native
    scene.choose("Port")
    scene.choose("Centre")
    assert scene.fire() == []
    native.choice.used.emit()  # an arrow pressed at the end of the list: no other line
    assert scene.fire() == [] and not scene.made._timer.isActive()


def test_a_line_of_the_list_of_one_feature_is_told_once_it_changed(scene):
    """``activated`` comes once the list is on the line chosen: the choice before is not read then."""
    native = scene.native
    native.picked = ["Port"]
    scene.dock.line.setCurrentIndex(1)  # the line changes, then the list says it was chosen
    native.choice.used.emit()
    assert scene.fire() == [(False, "filter")]
    _APP.processEvents()
    native.choice.used.emit()  # the same line chosen again, after the filter was undone: nothing changed
    assert scene.fire() == [(False, "filter")]


def test_another_group_chosen_does_not_filter_what_it_holds(scene):
    """One, Several, Expression: ``_choose`` tells ``used`` then switches; what the group holds was not chosen now."""
    native, dock = scene.native, scene.dock
    native.choice.used.emit()
    dock.current_exploring_groupbox = "multiple_selection"
    native.picked = ["Port", "Gare"]
    native.choice.switched.emit("multiple_selection")
    assert not scene.made._timer.isActive() and not dock.launched
    _APP.processEvents()
    assert not dock.launched


def test_a_list_open_waits_until_it_is_closed(scene):
    scene.popup[0] = object()  # the list of several features
    scene.choose("Port")
    assert scene.fire() == [] and scene.made._timer.isActive()
    scene.popup[0] = None
    assert scene.fire() == [(False, "filter")]


def test_an_arrow_held_is_filtered_once_it_is_let_go(scene):
    scene.buttons[0] = QtCore.Qt.MouseButton.LeftButton
    scene.choose("Port")
    scene.native.picked = ["Gare"]  # the list goes on, the arrow repeats
    assert scene.fire() == [] and scene.made._timer.isActive()
    scene.buttons[0] = QtCore.Qt.MouseButton.NoButton
    assert scene.fire() == [(False, "filter")]


@pytest.mark.parametrize("busy", ["launched", "filtering", "panel", "operation"])
def test_one_task_at_a_time_the_last_choice_is_filtered_once_it_is_over(scene, busy):
    dock, native = scene.dock, scene.native
    if busy == "launched":  # Filter clicked, the band has not taken it yet
        native._launched = (native.key("Centre"),)
    elif busy == "filtering":
        dock._filtering_in_progress = True
    elif busy == "panel":
        dock._fm_modules.working = lambda: True
    else:
        scene.busy[0] = "FilterMate is already running"
    scene.choose("Port")
    scene.choose("Gare")  # the last gesture is the one taken
    assert scene.fire() == [] and scene.made._timer.isActive()
    assert scene.fire() == []  # still under way: waits, however long
    native._launched, dock._filtering_in_progress, scene.busy[0] = None, False, ""
    dock._fm_modules.working = lambda: False
    assert scene.fire() == [(False, "filter")]  # once
    assert not scene.made._timer.isActive()


def test_a_choice_made_during_a_task_is_filtered_with_what_filtering_says_once_it_is_over(scene):
    """The dock may write FILTERING again at the end of a task: the gesture is not lost for it."""
    native = scene.native
    native._launched = (native.key("Centre"),)
    scene.choose("Port")
    assert scene.fire() == []
    native._launched, native.way = None, "add"
    assert scene.fire() == [(False, "filter")]


def test_a_choice_made_during_a_task_is_not_filtered_when_the_lists_fell_on_another(scene):
    native = scene.native
    native._launched = (native.key("Centre"),)
    scene.choose("Port")
    assert scene.fire() == []
    native._launched, native.picked = None, ["Gare"]  # read again after the filter
    assert scene.fire() == [] and not scene.made._timer.isActive()


def test_a_choice_made_during_a_task_that_already_filtered_it_is_not_filtered_twice(scene):
    native = scene.native
    native._launched = (native.key("Centre"),)
    scene.choose("Port")
    assert scene.fire() == []
    native._launched, native.held = None, {native.key("Port")}
    assert scene.fire() == [] and not scene.made._timer.isActive()


@pytest.mark.parametrize("slip", [AttributeError, KeyError, RuntimeError, TypeError])
def test_a_list_gone_during_the_pause_filters_nothing(scene, slip):
    scene.choose("Port")

    def gone():
        raise slip("the list went away")
    scene.native._extras._vector_choice = gone
    assert scene.fire() == [] and not scene.made._timer.isActive()


# --- the expression ------------------------------------------------------------------------------------------------


def expression_group(scene, typed=""):
    scene.dock.current_exploring_groupbox, scene.native.typed = TYPED, typed
    scene.dock.field.lineEdit().setText(typed)


def enter(scene):
    """Enter in the field of the expression: whether its line had it (False when it was taken before)."""
    line, seen = scene.dock.field.lineEdit(), []

    def pressed():
        seen.append(True)
    line.returnPressed.connect(pressed)
    QtWidgets.QApplication.sendEvent(line, QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, QtCore.Qt.Key.Key_Return,
                                                           QtCore.Qt.KeyboardModifier.NoModifier))
    line.returnPressed.disconnect(pressed)
    return bool(seen)


def test_an_expression_typed_does_not_filter_until_enter(scene):
    dock, native = scene.dock, scene.native
    expression_group(scene)
    for text in ('"population"', '"population" >', '"population" > 1000'):
        native.typed = text
        native.choice.used.emit()  # textEdited
    assert not scene.made._timer.isActive() and not dock.launched
    dock.field.lineEdit().setText('"population" > 1000')
    assert not enter(scene)  # taken: the editable list would add the line, which QGIS does not take, and empty it
    assert dock.mFieldExpressionWidget_exploring_custom_selection.kept == ['"population" > 1000']  # kept, as typed
    assert scene.made._timer.interval() == 0
    assert scene.fire() == [(False, "filter")]
    assert not enter(scene)  # Enter again: the one validated, nothing to filter
    assert scene.fire() == [(False, "filter")]
    native.typed = '"population" > 2000'
    dock.field.activated.emit(0)  # a line of its list
    assert scene.fire() == [(False, "filter")] * 2


def test_an_expression_qgis_cannot_read_is_not_filtered(scene):
    expression_group(scene, '"population" >')
    enter(scene)
    assert scene.fire() == []


def test_enter_keeps_the_expression_when_it_does_not_filter(scene):
    """« Filter directly » off, or another group: Enter is left to the field, which keeps the text and filters nothing
    (ui/widgets/expression_enter.py; Simon, 20/12/2026: « Corriger »). It emptied the field."""
    field = scene.dock.mFieldExpressionWidget_exploring_custom_selection
    scene.option[0] = False
    expression_group(scene, '"population" > 1000')
    assert not enter(scene) and not scene.made._timer.isActive()
    assert field.kept == ['"population" > 1000'] and scene.dock.field.lineEdit().text() == '"population" > 1000'
    scene.option[0] = True
    scene.dock.current_exploring_groupbox = "single_selection"
    assert not enter(scene) and not scene.made._timer.isActive()
    assert field.kept == ['"population" > 1000'] * 2 and not scene.dock.launched


def test_an_expression_waits_for_the_dock_to_take_it(scene):
    """The dock takes an expression after a pause of its own (``_schedule_expression_change``): Filter after it."""
    dock = scene.dock
    expression_group(scene, '"population" > 1000')
    enter(scene)
    dock._pending_expression_change = (TYPED, '"population" > 1000')
    assert scene.fire() == [] and scene.made._timer.isActive()
    dock._pending_expression_change = None
    assert scene.fire() == [(False, "filter")]


def test_an_expression_filtered_by_the_button_is_not_filtered_again_by_enter(scene):
    dock, native = scene.dock, scene.native
    expression_group(scene, '"population" > 1000')
    native._launched = (native.key(group=TYPED, expression='"population" > 1000'),)
    dock.launchingTask.emit("filter")  # Filter clicked (NativeDuo._on_task recorded it first)
    native._launched = None  # then Unfilter: nothing held
    enter(scene)
    assert scene.fire() == []


@pytest.mark.parametrize("closed", ["ok", "cancel", "ok unchanged"])
def test_the_expression_builder_filters_what_it_is_closed_with(scene, closed):
    dock, native = scene.dock, scene.native
    expression_group(scene, '"population" > 1000')
    scene.modal[0] = object()
    dock.builder.pressed.emit()
    assert scene.fire() == [] and scene.made._timer.isActive()  # its window is open
    scene.modal[0] = None
    if closed == "ok":
        native.typed = '"population" > 5000'
    assert scene.fire() == ([(False, "filter")] if closed == "ok" else [])


def test_a_mode_round_trip_does_not_filter_the_expression(scene):
    native = scene.native
    expression_group(scene, '"population" > 1000')
    native.choice.used.emit()  # Expression → One: told before the switch
    native.choice.switched.emit("single_selection")
    scene.dock.current_exploring_groupbox = "single_selection"
    native.choice.used.emit()  # back to Expression
    native.choice.switched.emit(TYPED)
    expression_group(scene, '"population" > 1000')
    assert not scene.made._timer.isActive() and not scene.dock.launched


# --- Filter of the bar ---------------------------------------------------------------------------------------------


def test_filter_of_the_bar_is_off_while_the_band_says_nothing_waits(scene):
    """The mockup: nothing to validate, Filter is off with the tooltip of the panels; on again for a choice that
    waits, as the dock has it (FILTERING open), with no refresh of the dock. Undo, Redo, Compare and Unfilter are not
    touched here."""
    dock, band, made = scene.dock, scene.band, scene.made
    button = dock.pushButton_action_filter
    made.sync_filter()
    assert button.isEnabled() and not made.idle()  # a choice waits: as the dock has it
    band.setProperty("fm_state", "kept")  # the band drawn again after the filter
    _APP.processEvents()
    assert made.idle() and not button.isEnabled()
    band.setProperty("fm_state", "chosen")
    _APP.processEvents()
    assert button.isEnabled()  # the dock says again what Filter does
    band.setProperty("fm_state", "rest")  # nothing chosen
    _APP.processEvents()
    assert not button.isEnabled()
    dock.filtering_active = False  # FILTERING closed: off, as the dock has it
    band.setProperty("fm_state", "chosen")
    _APP.processEvents()
    assert not button.isEnabled()
    dock.filtering_active = True
    button.setEnabled(True)  # FILTERING open again (select_tabTools_index)
    band.setProperty("fm_state", "kept")
    _APP.processEvents()
    assert not button.isEnabled()
    scene.option[0] = False
    made.sync_filter()
    assert button.isEnabled() and not made.idle()


def test_filter_stays_off_during_the_pause_of_a_filter_about_to_go(scene):
    dock, band, made, native = scene.dock, scene.band, scene.made, scene.native
    button = dock.pushButton_action_filter
    band.setProperty("fm_state", "kept")
    _APP.processEvents()
    assert not button.isEnabled()
    scene.choose("Port")
    band.setProperty("fm_state", "chosen")  # the band says the new choice
    _APP.processEvents()
    assert not button.isEnabled() and made._again.isActive()
    assert scene.fire() == [(False, "filter")]
    native._launched = (native.key("Port"),)  # NativeDuo._on_task: the band has not taken it yet
    made.sync_filter()
    assert not button.isEnabled()  # until the band takes it
    native._launched = None  # refused: nothing kept, the band still says the choice waits
    made._again.stop()
    made.sync_filter()
    assert button.isEnabled()


def test_filter_is_on_again_once_a_gesture_that_changed_nothing_is_over(scene):
    dock, band, made = scene.dock, scene.band, scene.made
    band.setProperty("fm_state", "kept")
    _APP.processEvents()
    scene.native.choice.used.emit()
    band.setProperty("fm_state", "chosen")
    _APP.processEvents()
    assert not dock.pushButton_action_filter.isEnabled()
    assert scene.fire() == []
    _APP.processEvents()
    assert dock.pushButton_action_filter.isEnabled()


def test_filter_is_not_turned_on_by_it_when_the_dock_turned_it_off(scene):
    dock, made = scene.dock, scene.made
    dock.pushButton_action_filter.setEnabled(False)  # FILTERING closed, a task: the dock's own reasons
    scene.band.setProperty("fm_state", "chosen")
    made.sync_filter()
    assert not dock.pushButton_action_filter.isEnabled()


def test_retired_it_leaves_the_project_alone(scene):
    made, native = scene.made, scene.native
    made._said = native.key(group=TYPED, expression="x")
    scene.choose("Port")
    made.retire()
    assert not made._timer.isActive()
    scene.project.readProject.emit()
    assert made._said == native.key(group=TYPED, expression="x")  # no longer told
