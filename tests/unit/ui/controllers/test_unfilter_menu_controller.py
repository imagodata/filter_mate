# -*- coding: utf-8 -*-
"""The Unfilter button of the dock: what a click does, and the bubble menu of the choice (2026-12-01).

Real Qt widgets (PyQt5, offscreen) for the menu; the dock, the public operations, the message bar and the history of
the agent are stand-ins. Loaded by path under a private package name with ``qgis.PyQt`` pointing at PyQt5 for the
import only (the root conftest mocks Qt for the other tests). The bubble drawing is checked in QGIS
(tests/qgis_headless). Skipped without PyQt5.
"""
import importlib
import os
import pathlib
import sys
import types
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

QtWidgets = pytest.importorskip("PyQt5.QtWidgets")
from PyQt5 import QtCore, QtGui, QtTest  # noqa: E402

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "_fm_unfilter_menu_test"


def _load():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    qt_names = ("qgis.PyQt", "qgis.PyQt.QtCore", "qgis.PyQt.QtGui", "qgis.PyQt.QtWidgets")
    saved = {name: sys.modules.get(name) for name in qt_names}
    sys.modules.update({"qgis.PyQt": types.ModuleType("qgis.PyQt"), "qgis.PyQt.QtCore": QtCore,
                        "qgis.PyQt.QtGui": QtGui, "qgis.PyQt.QtWidgets": QtWidgets})
    try:
        for suffix, path in (("", ""), (".ui", "ui"), (".ui.controllers", "ui/controllers"),
                             (".ui.layout", "ui/layout"),
                             (".core", "core"), (".core.services", "core/services")):
            package = types.ModuleType(_PKG + suffix)
            package.__path__ = [str(_ROOT / path)]
            package.__package__ = _PKG + suffix
            sys.modules[_PKG + suffix] = package
        module = importlib.import_module(f"{_PKG}.ui.controllers.unfilter_menu_controller")
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous
    return app, module


_APP, module = _load()
FilteredLayerRow = sys.modules[f"{_PKG}.core.services.unfilter_choice"].FilteredLayerRow

ROW1 = FilteredLayerRow("id1", "L1", "x = 1", False)
ROW2 = FilteredLayerRow("id2", "L2", "y = 2", False)
ROW3 = FilteredLayerRow("id3", "L3", "z = 3", False)
RASTER = FilteredLayerRow("r1", "Ortho", "", True)


def _state(row):
    return {"id": row.layer_id, "name": row.name, "kind": "vector", "subset": row.subset, "derived": row.derived}


class Bar:
    """The message bar: what was said, and the last text."""

    def __init__(self):
        self.said = []

    @property
    def last_text(self):
        return self.said[-1][1]


@pytest.fixture
def bar(monkeypatch):
    said = Bar()
    feedback = types.ModuleType(_PKG + ".infrastructure.feedback")
    feedback.show_info = lambda text: said.said.append(("info", text))
    feedback.show_success = lambda text: said.said.append(("success", text))
    feedback.show_warning = lambda text: said.said.append(("warning", text))
    monkeypatch.setitem(sys.modules, _PKG + ".infrastructure", types.ModuleType(_PKG + ".infrastructure"))
    sys.modules[_PKG + ".infrastructure"].__path__ = []
    monkeypatch.setitem(sys.modules, _PKG + ".infrastructure.feedback", feedback)
    monkeypatch.setitem(sys.modules, _PKG + ".infrastructure.wording",
                        SimpleNamespace(labelled=lambda label, text: f"{label}: {text}"))
    return said


@pytest.fixture
def ops(monkeypatch):
    fake = MagicMock()
    fake.busy_reason.return_value = ""
    fake.clear_filters.return_value = SimpleNamespace(done={"id1": "L1"}, skipped={}, error="")
    fake.filter_state.return_value = []
    monkeypatch.setattr(module, "_operations", lambda: fake)
    return fake


@pytest.fixture
def dock():
    dock = MagicMock()
    button = MagicMock()
    button.toolTip.return_value = "Unfilter"
    dock.pushButton_action_unfilter = button
    dock.current_layer = None
    dock.PROJECT_LAYERS = {}
    dock._fm_modules = None
    dock._fm_layout_editor = None
    return dock


@pytest.fixture
def project(monkeypatch):
    project = MagicMock()
    project.mapLayers.return_value = {}
    monkeypatch.setattr(module, "QgsProject", SimpleNamespace(instance=lambda: project))
    return project


@pytest.fixture
def ctrl(dock, ops, bar, project, monkeypatch):
    controller = module.UnfilterMenuController(dock)
    state = SimpleNamespace(rows=[ROW1, ROW2], last=[], active="")
    monkeypatch.setattr(controller, "_rows", lambda: list(state.rows))
    monkeypatch.setattr(controller, "_last_turn_ids", lambda: list(state.last))
    monkeypatch.setattr(controller, "_active_id", lambda panels=None: state.active)
    controller.state = state
    yield controller
    controller.teardown()


def _labels(menu):
    return [action.text() for action in menu.actions() if action.text()]


def _action(menu, text):
    return next(action for action in menu.actions() if action.text() == text or action.text().startswith(text))


# --- the click -------------------------------------------------------------------------------------------------------

def _cleared(ops, layer_ids):
    """The layers put back through the API, in the history of the button (what Undo of the dock walks)."""
    ops.clear_filters.assert_called_once()
    call = ops.clear_filters.call_args
    return call.args == (layer_ids,) and call.kwargs["history_key"] == "filtermate_unfilter" and call.kwargs[
        "said"].startswith("Unfilter: ")


def _opened(ctrl, monkeypatch):
    opened = []
    monkeypatch.setattr(ctrl, "_popup", lambda rows, button=None, panels=None: opened.append(rows))
    return opened


def test_a_click_unfilters_the_active_layer_alone(ctrl, ops, monkeypatch):
    opened = _opened(ctrl, monkeypatch)
    ctrl.state.active = "id2"
    assert ctrl.handle_click() is True
    assert _cleared(ops, ["id2"])
    assert opened == []


def test_unfilter_of_the_layer_of_filtering_is_one_step_of_the_one_history_and_no_second_one_in_the_dock(
        ctrl, ops, dock, monkeypatch):
    """Review of 18/12/2026: the click emptied the layer without a word to the history. It is now a step of the
    one history (``UNFILTER_KEY``), walked with the others; writing it in the history of the dock too would make
    Undo take two steps for one click."""
    _opened(ctrl, monkeypatch)
    layer = MagicMock()
    layer.id.return_value = "id2"
    layer.subsetString.return_value = '"a" = 1'
    dock.current_layer, dock.PROJECT_LAYERS = layer, {"id2": {}}
    ctrl.state.active = "id2"
    ops.clear_filters.return_value = SimpleNamespace(done={"id2": "L2"}, skipped={}, error="")
    assert ctrl.handle_click() is True
    assert ops.clear_filters.call_args.kwargs["history_key"] == module.UNFILTER_KEY
    dock.filter_mate_app._push_filter_to_history.assert_not_called()
    dock.undoRedoStateRequested.emit.assert_called_once_with()  # Undo is lit at once, with no panel open too


def test_nothing_unfiltered_asks_nothing_of_the_bar(ctrl, ops, dock, monkeypatch):
    _opened(ctrl, monkeypatch)
    ctrl.state.active = "id2"
    ops.clear_filters.return_value = SimpleNamespace(done={}, skipped={}, error="")
    ctrl.handle_click()
    dock.undoRedoStateRequested.emit.assert_not_called()


def test_the_choice_of_a_click_is_read_without_acting(ctrl, ops, monkeypatch):
    """Friction 15: the tooltip says what a click would do; reading it does nothing."""
    opened = _opened(ctrl, monkeypatch)
    assert ctrl.choice() == (module.UnfilterMode.MENU, [ROW1.name, ROW2.name], False)
    ctrl.state.active = "id1"
    assert ctrl.choice() == (module.UnfilterMode.ACTIVE, [ROW1.name], True)
    ctrl.state.rows = [ROW1]
    assert ctrl.choice() == (module.UnfilterMode.ACTIVE, [ROW1.name], False)
    ctrl.state.rows = []
    assert ctrl.choice() == (module.UnfilterMode.NONE, [], False)
    assert opened == [] and not ops.clear_filters.called


def test_only_other_layers_filtered_open_the_bubble(ctrl, ops, monkeypatch):
    opened = _opened(ctrl, monkeypatch)
    ctrl.state.active = "id9"
    assert ctrl.handle_click() is True
    assert opened == [[ROW1, ROW2]]
    ops.clear_filters.assert_not_called()


class _Panels:
    """The panels the dock shows: what they hold, what they were asked to give back."""

    def __init__(self, held):
        self.held, self.asked, self.update_actions = held, [], MagicMock()

    def active_id(self):
        return "m1"

    def filtering(self, names=None):
        return ["m1"] if self.held else []

    def holding(self, layer_ids):
        return ["m1"] if self.held & set(layer_ids) else []

    def release(self, layer_ids, whole=False, names=None):
        self.asked.append((list(layer_ids), whole, names))
        return self.held & set(layer_ids)


class _PanelsWithSteps(_Panels):
    """Those that say their steps, as ModulesController does (``marks``, ``together_since``)."""

    def __init__(self, held):
        super().__init__(held)
        self.together = []

    def marks(self):
        return {"m1": 3}

    def together_since(self, marks, also=None):
        self.together.append((marks, also))


def test_the_layers_a_panel_gave_back_and_those_the_button_cleared_are_one_step_of_undo(ctrl, ops, dock):
    """2026-12-18 (review): several layers chosen in the menu, one of them held by a panel: Undo took two steps, the
    one of the panel and the one of the button. The panels are told both were made by one click."""
    dock._fm_modules = panels = _PanelsWithSteps({"id1"})
    history = ops._api_service.return_value.history
    history.peek_undo.side_effect = [None, SimpleNamespace(op_id=9)]  # before the click, then its operation
    ops.clear_filters.return_value = SimpleNamespace(done={"id2": "L2"}, skipped={}, error="")
    menu = ctrl._build_menu([ROW1, ROW2], [])
    _action(menu, "All filtered layers").trigger()
    assert _cleared(ops, ["id2"]) and panels.together == [({"m1": 3}, {module.UNFILTER_KEY: 9})]


def test_a_panel_that_made_a_step_and_released_no_layer_is_told_of_the_click_too(ctrl, ops, dock):
    """A panel that failed after a step of its own gives no layer back: the button clears them all, in the same step
    (the panels tell which of them made one since the marks: ``DuoActions.together_since``)."""
    dock._fm_modules = panels = _PanelsWithSteps(set())
    ops._api_service.return_value.history.peek_undo.side_effect = [None, SimpleNamespace(op_id=9)]
    ops.clear_filters.return_value = SimpleNamespace(done={"id2": "L2"}, skipped={}, error="")
    menu = ctrl._build_menu([ROW1, ROW2], [])
    _action(menu, "All filtered layers").trigger()
    assert panels.together == [({"m1": 3}, {module.UNFILTER_KEY: 9})]


def test_a_click_that_cleared_nothing_is_no_step_to_put_with_those_of_the_panels(ctrl, ops, dock):
    dock._fm_modules = panels = _PanelsWithSteps({"id1"})
    step = SimpleNamespace(op_id=4)  # the last click before this one: still the last
    ops._api_service.return_value.history.peek_undo.side_effect = [step, step]
    ops.clear_filters.return_value = SimpleNamespace(done={"id2": "L2"}, skipped={}, error="")
    menu = ctrl._build_menu([ROW1, ROW2], [])
    _action(menu, "All filtered layers").trigger()
    assert panels.together == []


class _Blocks(_PanelsWithSteps):
    """The panels of two blocks of the panels window: m1 and m2 hold ``id1``, m1 ``id2`` too, m3 ``id2`` from before."""

    def __init__(self):
        super().__init__({"id1", "id2"})
        self.applied = {"m1": {"id1", "id2"}, "m2": {"id1"}, "m3": {"id2"}}
        self.busy = False

    def working(self):
        return self.busy

    def holding(self, layer_ids):
        return [name for name, held in self.applied.items() if held & set(layer_ids)]

    def release(self, layer_ids, whole=False, names=None):
        self.asked.append((list(layer_ids), whole, names))
        return {layer_id for name in names for layer_id in self.applied[name] & set(layer_ids)}


def test_a_block_that_keeps_the_filter_of_another_takes_back_its_own_there_and_the_rest_whole(ctrl, ops, dock):
    """« Unfilter » of a block of the panels window answered « Keep » (20/12/2026): on the layer the other block
    filters too, its panels alone take back what they wrote; its other layers lose their whole filter, as from the
    menu, given back by every panel that holds one, cleared by the button when none does. One step of Undo."""
    dock._fm_modules = panels = _Blocks()
    ops._api_service.return_value.history.peek_undo.side_effect = [None, SimpleNamespace(op_id=9)]
    ops.clear_filters.return_value = SimpleNamespace(done={"id3": "L3"}, skipped={}, error="")
    ctrl.unfilter(["id1", "id2", "id3"], kept=["id1"], panels=["m1"])
    assert panels.asked == [(["id1", "id2", "id3"], ["id2", "id3"], ["m1"]), (["id2", "id3"], True, ["m3"])]
    assert _cleared(ops, ["id3"])  # « id1 » keeps the filter of m2: never cleared
    assert panels.together == [({"m1": 3}, None), ({"m1": 3}, {module.UNFILTER_KEY: 9})]


def test_a_block_that_keeps_while_a_panel_works_asks_the_panels_once(ctrl, ops, dock):
    """Review of 20/12/2026: a panel at work, the panels said « Wait for filtering to finish. » twice (the block's,
    then those holding the rest): asked once, they say it once, and nothing is cleared."""
    dock._fm_modules = panels = _Blocks()
    panels.busy = True
    panels.release = lambda layer_ids, whole=False, names=None: panels.asked.append(
        (list(layer_ids), whole, names)) or set(layer_ids)  # as DuoActions.release while busy: said, all left
    ctrl.unfilter(["id1", "id2", "id3"], kept=["id1"], panels=["m1"])
    assert panels.asked == [(["id1", "id2", "id3"], False, ["m1"])]
    ops.clear_filters.assert_not_called()


def test_a_panel_shown_gives_back_the_layer_it_filters(ctrl, ops, dock):
    """Its own conditions, in a step of its Undo: what is left was there before it, and goes with another click."""
    dock._fm_modules = panels = _Panels({"id1"})
    ctrl.state.active = "id1"
    assert ctrl.handle_click() is True
    assert panels.asked == [(["id1"], False, ["m1"])]
    ops.clear_filters.assert_not_called()
    ctrl.state.active = "id2"  # filtered by another hand
    assert ctrl.handle_click() is True
    assert _cleared(ops, ["id2"])


def test_exploring_and_filtering_open_a_panel_gives_back_its_layer_with_nothing_left_on_it(ctrl, ops, dock, monkeypatch):
    """The panel kept saying it filtered a layer emptied under it, and its Undo did nothing."""
    dock._fm_modules = panels = _Panels({"id1"})
    monkeypatch.setattr(ctrl, "_served", lambda _panels: False)
    ctrl.state.active = "id1"
    assert ctrl.handle_click() is True
    assert panels.asked == [(["id1"], True, ["m1"])]
    ops.clear_filters.assert_not_called()


def test_the_layers_ticked_are_left_without_any_filter(ctrl, ops, dock):
    dock._fm_modules = panels = _Panels({"id1"})
    menu = ctrl._build_menu([ROW1, ROW2], [])
    _action(menu, "All filtered layers").trigger()
    assert panels.asked == [(["id1", "id2"], True, ["m1"])]
    assert _cleared(ops, ["id2"])


def test_panels_that_hold_layers_emptied_elsewhere_take_the_click(ctrl, dock, bar):
    dock._fm_modules = _Panels({"id1"})
    ctrl.state.rows = []
    assert ctrl.handle_click() is False and bar.said == []
    dock._fm_modules = _Panels(set())
    assert ctrl.handle_click() is True and bar.said == [("warning", "No active filter")]


def test_nothing_filtered_takes_the_click_says_so_and_greys(ctrl, ops, dock, bar):
    ctrl.state.rows = []
    assert ctrl.handle_click() is True
    ops.clear_filters.assert_not_called()
    assert bar.said == [("warning", "No active filter")]
    dock.pushButton_action_unfilter.setEnabled.assert_called_with(False)


def test_an_error_while_deciding_leaves_the_historical_path(ctrl, monkeypatch):
    def broken():
        raise RuntimeError("layer gone")
    monkeypatch.setattr(ctrl, "_rows", broken)
    assert ctrl.handle_click() is False


def test_right_click_forces_the_bubble_even_when_the_target_is_obvious(ctrl, monkeypatch):
    opened = _opened(ctrl, monkeypatch)
    ctrl.show_menu()
    assert opened == [[ROW1, ROW2]]


def test_right_click_with_one_layer_still_opens_the_bubble(ctrl, monkeypatch):
    opened = _opened(ctrl, monkeypatch)
    ctrl.state.rows = [ROW1]
    ctrl.show_menu(QtCore.QPoint(1, 1))
    assert opened == [[ROW1]]


def test_right_click_with_nothing_filtered_opens_nothing(ctrl, monkeypatch, dock, bar):
    opened = _opened(ctrl, monkeypatch)
    ctrl.state.rows = []
    ctrl.show_menu()
    assert opened == []
    dock.pushButton_action_unfilter.setEnabled.assert_called_with(False)
    assert bar.said == [("warning", "No active filter")]  # as a left click says it (review 2026-12-01)


# --- unfiltering -----------------------------------------------------------------------------------------------------

def test_busy_unfilters_nothing_and_says_why(ctrl, ops, bar):
    ops.busy_reason.return_value = "export running"
    ctrl._unfilter(["id1"])
    ops.clear_filters.assert_not_called()
    # The reason comes from the API in English: a translated sentence comes first.
    assert bar.said == [("warning", "Unfilter not done: export running")]


def test_a_refusal_of_the_operation_is_not_called_no_active_filter(ctrl, ops, bar):
    """A task started between busy_reason and clear_filters: the operation refuses, the user is told why."""
    ops.clear_filters.return_value = SimpleNamespace(done={}, skipped={}, error="a filter is still running",
                                                     details={"busy": True})
    ctrl._unfilter(["id1"])
    assert bar.said == [("warning", "Unfilter not done: a filter is still running")]


def test_an_error_of_the_operation_is_logged_and_said_not_raised(ctrl, ops, bar, caplog):
    ops.clear_filters.side_effect = RuntimeError("provider gone")
    with caplog.at_level("WARNING", logger="FilterMate.unfilter_menu"):
        ctrl._unfilter(["id1"])  # must not raise into the Python error dialog of QGIS
    assert bar.said == [("warning", "Unfilter failed: see the FilterMate log")]
    assert any(record.exc_info and "provider gone" in str(record.exc_info[1]) for record in caplog.records)


def test_the_layers_unfiltered_are_named(ctrl, ops, bar):
    ops.clear_filters.return_value = SimpleNamespace(done={"id1": "L1", "id2": "L2"}, skipped={}, error="")
    ctrl._unfilter(["id1", "id2"])
    assert bar.said[-1] == ("success", "Unfiltered: L1, L2")


def test_nothing_unfiltered_says_so_without_a_success(ctrl, ops, bar):
    ops.clear_filters.return_value = SimpleNamespace(done={}, skipped={"L1": "not filtered"}, error="")
    ctrl._unfilter(["id1"])
    assert bar.said == [("warning", "No active filter")]


@pytest.mark.parametrize("done", [{}, {"id2": "L2"}])
def test_a_layer_that_could_not_be_put_back_is_named_never_called_not_filtered(ctrl, ops, bar, done):
    """Its source does not open any more: it is still filtered, « No active filter » was false."""
    ops.clear_filters.return_value = SimpleNamespace(done=done, skipped={}, error="", failed={"L1": "no source"})
    ctrl._unfilter(["id1", "id2"])
    assert bar.said == [*([("success", "Unfiltered: L2")] if done else []),
                        ("warning", "Unfilter not done: L1: no source")]


def test_unfiltering_does_not_ask_the_agent_protection(ctrl, ops, dock):
    ctrl._unfilter(["id1"])
    dock._refuse_protected.assert_not_called()


# --- the button ------------------------------------------------------------------------------------------------------

def test_nothing_filtered_disables_with_tooltip(ctrl, dock):
    ctrl.state.rows = []
    ctrl.refresh_enabled()
    dock.pushButton_action_unfilter.setEnabled.assert_called_with(False)
    dock.pushButton_action_unfilter.setToolTip.assert_called_with("No active filter")


def test_filtered_layers_enable_and_give_back_the_original_tooltip(ctrl, dock):
    button = dock.pushButton_action_unfilter
    ctrl.state.rows = []
    ctrl.refresh_enabled()
    button.toolTip.return_value = "No active filter"  # what the button now shows
    ctrl.state.rows = [ROW1]
    ctrl.refresh_enabled()
    button.setEnabled.assert_called_with(True)
    button.setToolTip.assert_called_with("Unfilter")


def test_a_button_a_panel_turned_on_does_not_say_no_active_filter(ctrl, dock, monkeypatch):
    """Nothing is filtered, but the panel shown has choices to give back: its button is on, and says what it does."""
    button = dock.pushButton_action_unfilter
    ctrl.state.rows = []
    ctrl.refresh_enabled()  # FILTERING shown: greyed, « No active filter »
    button.toolTip.return_value = "No active filter"
    button.isEnabled.return_value = True  # the panel turns it on (``update_actions``)
    dock._fm_modules = MagicMock()
    import importlib
    context = importlib.import_module(_PKG + ".ui.layout.action_context")
    monkeypatch.setattr(context, "active_module_id", lambda _dock: "m1")
    ctrl.refresh_enabled()
    button.setToolTip.assert_called_with("Unfilter")


def test_a_button_that_never_lost_its_tooltip_keeps_it(ctrl, dock):
    ctrl.refresh_enabled()
    dock.pushButton_action_unfilter.setEnabled.assert_called_with(True)
    assert all(call.args != ("No active filter",) for call in dock.pushButton_action_unfilter.setToolTip.call_args_list)


def test_the_button_takes_a_right_click_menu(dock, ops, bar, project):
    controller = module.UnfilterMenuController(dock)
    button = dock.pushButton_action_unfilter
    button.setContextMenuPolicy.assert_called_once_with(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
    button.customContextMenuRequested.connect.assert_called_once_with(controller.show_menu)
    controller.teardown()
    button.customContextMenuRequested.disconnect.assert_called_once_with(controller.show_menu)


def test_the_project_signals_are_watched_and_given_back(dock, ops, bar, project):
    layer = MagicMock()
    layer.id.return_value = "id1"
    project.mapLayers.return_value = {"id1": layer}
    controller = module.UnfilterMenuController(dock)
    layer.subsetStringChanged.connect.assert_called_once()
    layer.dataSourceChanged.connect.assert_called_once()
    project.layersAdded.connect.assert_called_once()
    project.layersWillBeRemoved.connect.assert_called_once_with(controller._on_layers_will_be_removed)
    project.layersRemoved.connect.assert_called_once()
    controller.teardown()
    layer.subsetStringChanged.disconnect.assert_called_once()
    layer.dataSourceChanged.disconnect.assert_called_once()
    project.layersAdded.disconnect.assert_called_once()
    project.layersWillBeRemoved.disconnect.assert_called_once_with(controller._on_layers_will_be_removed)
    project.layersRemoved.disconnect.assert_called_once()


def test_a_layer_about_to_be_removed_gives_back_its_connections_while_it_lives(dock, ops, bar, project):
    layer = MagicMock()
    layer.id.return_value = "id1"
    project.mapLayers.return_value = {"id1": layer}
    controller = module.UnfilterMenuController(dock)
    controller._on_layers_will_be_removed(["id1", "unknown"])
    layer.subsetStringChanged.disconnect.assert_called_once_with(controller._schedule_refresh)
    layer.dataSourceChanged.disconnect.assert_called_once_with(controller._schedule_refresh)
    assert "id1" not in controller._layer_connections
    controller._on_layers_removed(["id1"])  # then layersRemoved: nothing touched again
    controller.teardown()
    assert layer.subsetStringChanged.disconnect.call_count == 1


def test_teardown_twice_is_harmless_and_stops_the_button(ctrl, dock, project):
    ctrl.teardown()
    ctrl.teardown()  # the controller integration, then the dock (release_qgis_connections)
    assert project.layersAdded.disconnect.call_count == 1
    dock.pushButton_action_unfilter.setEnabled.reset_mock()
    ctrl.refresh_later()  # a section change during the unload
    assert not ctrl._timer.isActive()
    ctrl.refresh_enabled()
    dock.pushButton_action_unfilter.setEnabled.assert_not_called()


def test_a_layer_removed_is_forgotten_without_touching_its_signals(dock, ops, bar, project):
    """layersRemoved comes after the C++ layer is deleted: disconnecting then crashed QGIS (smoke, 2026-12-01)."""
    layer = MagicMock()
    layer.id.return_value = "id1"
    project.mapLayers.return_value = {"id1": layer}
    controller = module.UnfilterMenuController(dock)
    controller._on_layers_removed(["id1"])
    layer.subsetStringChanged.disconnect.assert_not_called()
    layer.dataSourceChanged.disconnect.assert_not_called()
    assert "id1" not in controller._layer_connections
    controller.teardown()


def test_a_layer_added_is_watched_once(dock, ops, bar, project):
    controller = module.UnfilterMenuController(dock)
    layer = MagicMock()
    layer.id.return_value = "n1"
    controller._on_layers_added([layer, layer])
    layer.subsetStringChanged.connect.assert_called_once()
    controller.teardown()


def test_a_layer_without_subset_signal_is_left_alone(dock, ops, bar, project):
    controller = module.UnfilterMenuController(dock)
    raster = SimpleNamespace(id=lambda: "r1")
    controller._on_layers_added([raster])  # no subsetStringChanged: must not raise
    controller.teardown()


def test_a_dock_without_the_button_is_not_an_error(ops, bar, project):
    dock = SimpleNamespace(current_layer=None, PROJECT_LAYERS={})
    controller = module.UnfilterMenuController(dock)
    controller.refresh_enabled()
    controller.teardown()


# --- the data --------------------------------------------------------------------------------------------------------

def test_rows_come_from_the_filter_state(dock, ops, bar, project):
    ops.filter_state.return_value = [_state(ROW1), _state(RASTER)]
    controller = module.UnfilterMenuController(dock)
    assert controller._rows() == [ROW1, RASTER]
    controller.teardown()


def _sections(dock, shown, below=None, detached=()):
    dock._fm_sections = SimpleNamespace(
        section_shown=lambda key: True, is_open=lambda key: key in shown, bottom_key=lambda: below,
        detached=set(detached))


def test_the_active_layer_is_the_one_exploring_and_filtering_show(dock, ops, bar, project):
    """Else the one of QGIS: in a custom panel, under EXPORTING, or with the two sections out of view."""
    controller = module.UnfilterMenuController(dock)
    dock.current_layer = SimpleNamespace(id=lambda: "mine")
    dock.iface.activeLayer.return_value = SimpleNamespace(id=lambda: "qgis")
    _sections(dock, {"exploring"})
    assert controller._active_id() == "mine"
    _sections(dock, set(), below="filtering")
    assert controller._active_id() == "mine"
    _sections(dock, set(), below="filtering", detached={"filtering"})  # behind another tab
    assert controller._active_id() == "qgis"
    _sections(dock, set(), below="exporting")
    assert controller._active_id() == "qgis"
    _sections(dock, {"exploring"})
    assert controller._active_id(panels=["m1"]) == "qgis"
    dock._fm_modules = _Panels(set())
    assert controller._active_id() == "qgis"
    dock.iface.activeLayer.return_value = None
    assert controller._active_id() == "mine"
    dock.current_layer = None
    assert controller._active_id() == ""
    controller.teardown()


def _snapshot(layer_id, subset="", derived=False):
    return SimpleNamespace(layer_id=layer_id, subset=subset, derived=derived)


def test_last_turn_ids_are_the_layers_the_last_turn_changed(dock, ops, bar, project, monkeypatch):
    older = SimpleNamespace(changes=[(_snapshot("old"), _snapshot("old", "a = 1"))])
    newer = SimpleNamespace(changes=[(_snapshot("id1"), _snapshot("id1", "x = 1")),
                                     (_snapshot("id3"), _snapshot("id3", derived=True))])
    monkeypatch.setattr(module, "_turn_checkpoint", lambda: SimpleNamespace(applied=lambda: (older, newer)))
    controller = module.UnfilterMenuController(dock)
    assert controller._last_turn_ids() == ["id1", "id3"]
    controller.teardown()


def test_last_turn_ids_leave_out_the_layers_the_turn_unfiltered(dock, ops, bar, project, monkeypatch):
    """A layer the turn emptied is not "filtered by the last request", even when a later filter came on it."""
    turn = SimpleNamespace(changes=[(_snapshot("id1", "x = 1"), _snapshot("id1")),
                                    (_snapshot("id2"), _snapshot("id2", "y = 2"))])
    monkeypatch.setattr(module, "_turn_checkpoint", lambda: SimpleNamespace(applied=lambda: (turn,)))
    controller = module.UnfilterMenuController(dock)
    assert controller._last_turn_ids() == ["id2"]
    controller.teardown()


def test_last_turn_ids_empty_stack_or_failure(dock, ops, bar, project, monkeypatch):
    controller = module.UnfilterMenuController(dock)
    monkeypatch.setattr(module, "_turn_checkpoint", lambda: SimpleNamespace(applied=lambda: ()))
    assert controller._last_turn_ids() == []

    def broken():
        raise RuntimeError("history unavailable")
    monkeypatch.setattr(module, "_turn_checkpoint", lambda: SimpleNamespace(applied=broken))
    assert controller._last_turn_ids() == []
    controller.teardown()


# --- the bubble ------------------------------------------------------------------------------------------------------

def test_menu_lists_last_turn_only_when_still_filtered(ctrl):
    labels = _labels(ctrl._build_menu(rows=[ROW1, ROW2], last=["gone"]))
    assert not any(label.startswith("Last agent request") for label in labels)
    labels = _labels(ctrl._build_menu(rows=[ROW1, ROW2, ROW3], last=["id1", "id3", "gone"]))
    assert labels[0] == "Last agent request (L1, L3)"


def test_the_last_request_names_three_layers_at_most(ctrl):
    rows = [FilteredLayerRow(f"id{n}", f"L{n}", "x = 1", False) for n in range(1, 7)]
    labels = _labels(ctrl._build_menu(rows=rows, last=["id1", "id2", "id3", "id4", "id5"]))
    assert labels[0] == "Last agent request (L1, L2, L3, …)"
    labels = _labels(ctrl._build_menu(rows=rows, last=["id1", "id2", "id3"]))
    assert labels[0] == "Last agent request (L1, L2, L3)"


def test_the_last_request_is_left_out_when_it_is_every_filtered_layer(ctrl):
    labels = _labels(ctrl._build_menu(rows=[ROW1, ROW2], last=["id2", "id1"]))
    assert labels[0] == "All filtered layers (2)"
    assert not any(label.startswith("Last agent request") for label in labels)


def test_an_ampersand_in_a_layer_name_is_shown_not_taken_as_a_shortcut(ctrl, ops):
    roads = FilteredLayerRow("id7", "Roads & Rails", "x = 1", False)
    menu = ctrl._build_menu(rows=[roads, ROW1, ROW2], last=["id7"])
    box = next(action for action in menu.actions() if action.isCheckable() and action.data() == "id7")
    assert box.text() == "Roads && Rails" and box.iconText() == "Roads & Rails"
    assert _labels(menu)[0] == "Last agent request (Roads && Rails)"
    _action(menu, "Unfilter the selection").trigger()
    assert _cleared(ops, ["id7", "id1", "id2"])


def test_the_active_layer_comes_first_alone_ticked(ctrl, ops):
    ctrl.state.active = "id2"
    menu = ctrl._build_menu(rows=[ROW1, ROW2, ROW3], last=[])
    boxes = [action for action in menu.actions() if action.isCheckable()]
    assert [(box.text(), box.isChecked()) for box in boxes] == [
        ("L2 (active layer)", True), ("L1", False), ("L3", False)]
    boxes[1].setChecked(True)
    _action(menu, "Unfilter the selection").trigger()
    assert _cleared(ops, ["id2", "id1"])


def test_menu_entries_in_order(ctrl):
    menu = ctrl._build_menu(rows=[ROW1, ROW2], last=["id2"])
    assert _labels(menu) == ["Last agent request (L2)", "All filtered layers (2)", "L1", "L2", "Unfilter the selection"]
    assert [action.isSeparator() for action in menu.actions()].count(True) == 1


def test_menu_raster_derived_row_is_listed(ctrl):  # derived=True, subset=""
    menu = ctrl._build_menu(rows=[ROW1, RASTER], last=[])
    checks = [action for action in menu.actions() if action.isCheckable()]
    assert [action.text() for action in checks] == ["L1", "Ortho"]
    assert all(action.isChecked() for action in checks)
    assert "derived source" in checks[1].toolTip()
    assert checks[0].toolTip() == "x = 1"


def test_menu_tooltip_is_the_subset_cut_at_200_characters(ctrl):
    long = FilteredLayerRow("id9", "Big", "a" * 500, False)
    menu = ctrl._build_menu(rows=[long], last=[])
    check = next(action for action in menu.actions() if action.isCheckable())
    assert check.toolTip().startswith("a" * 200) and len(check.toolTip()) < 210


def test_all_filtered_layers_unfilters_every_row(ctrl, ops):
    menu = ctrl._build_menu(rows=[ROW1, ROW2], last=[])
    _action(menu, "All filtered layers").trigger()
    assert _cleared(ops, ["id1", "id2"])


def test_last_agent_request_unfilters_those_layers_only(ctrl, ops):
    menu = ctrl._build_menu(rows=[ROW1, ROW2, ROW3], last=["id3", "id1"])
    _action(menu, "Last agent request").trigger()
    assert _cleared(ops, ["id1", "id3"])


def test_the_selection_is_the_boxes_checked(ctrl, ops):
    menu = ctrl._build_menu(rows=[ROW1, ROW2, ROW3], last=[])
    _action(menu, "L2").setChecked(False)
    _action(menu, "Unfilter the selection").trigger()
    assert _cleared(ops, ["id1", "id3"])


def test_the_selection_is_greyed_when_nothing_is_checked(ctrl):
    menu = ctrl._build_menu(rows=[ROW1, ROW2], last=[])
    selection = _action(menu, "Unfilter the selection")
    assert selection.isEnabled()
    _action(menu, "L1").setChecked(False)
    assert selection.isEnabled()
    _action(menu, "L2").setChecked(False)
    assert not selection.isEnabled()
    _action(menu, "L2").setChecked(True)
    assert selection.isEnabled()


def test_a_click_on_a_box_does_not_close_the_menu(ctrl):
    menu = ctrl._build_menu(rows=[ROW1, ROW2], last=[])
    menu.show()
    try:
        box = _action(menu, "L1")
        QtTest.QTest.mouseMove(menu, menu.actionGeometry(box).center())
        QtTest.QTest.mouseClick(menu, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier,
                                menu.actionGeometry(box).center())
        assert menu.isVisible()
        assert not box.isChecked()
    finally:
        menu.close()


def test_a_click_on_a_command_closes_the_menu(ctrl, ops):
    menu = ctrl._build_menu(rows=[ROW1, ROW2], last=[])
    menu.show()
    try:
        command = _action(menu, "All filtered layers")
        QtTest.QTest.mouseMove(menu, menu.actionGeometry(command).center())
        QtTest.QTest.mouseClick(menu, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier,
                                menu.actionGeometry(command).center())
        assert not menu.isVisible()
        assert _cleared(ops, ["id1", "id2"])
    finally:
        menu.close()


def test_popup_dresses_the_menu_and_opens_it_under_the_button(ctrl, monkeypatch):
    seen = {}
    menu = MagicMock()
    monkeypatch.setattr(ctrl, "_build_menu", lambda rows, last, parent=None, panels=None:
                        seen.update(rows=rows, parent=parent) or menu)
    bubble = MagicMock()
    deleted = MagicMock()
    widgets = types.ModuleType(_PKG + ".ui.widgets.bubble_menu")
    widgets.bubble = bubble
    extras = types.ModuleType(_PKG + ".ui.controllers.coverage_dock_extras")
    extras.delete_when_closed = deleted
    monkeypatch.setitem(sys.modules, _PKG + ".ui.widgets", types.ModuleType(_PKG + ".ui.widgets"))
    sys.modules[_PKG + ".ui.widgets"].__path__ = []
    monkeypatch.setitem(sys.modules, _PKG + ".ui.widgets.bubble_menu", widgets)
    monkeypatch.setitem(sys.modules, _PKG + ".ui.controllers.coverage_dock_extras", extras)
    ctrl._popup([ROW1, ROW2])
    button = ctrl._dock.pushButton_action_unfilter
    assert seen == {"rows": [ROW1, ROW2], "parent": button}
    bubble.assert_called_once_with(menu, button)
    deleted.assert_called_once_with(menu)
    menu.exec.assert_called_once_with(button.mapToGlobal.return_value)


# --- the button follows what the signals of the layers do not tell -------------------------------------------------------

class QgsVectorTileLayer(MagicMock):
    """Named as the class of QGIS: the filter of a vector tile layer lives in its style rules."""


def test_a_raster_clipped_in_place_wakes_the_button(dock, ops, bar, project):
    raster = SimpleNamespace(id=lambda: "r1", dataSourceChanged=MagicMock())  # no subsetStringChanged
    controller = module.UnfilterMenuController(dock)
    controller._on_layers_added([raster])
    raster.dataSourceChanged.connect.assert_called_once_with(controller._schedule_refresh)
    controller.teardown()
    raster.dataSourceChanged.disconnect.assert_called_once_with(controller._schedule_refresh)


def test_a_vector_tile_layer_is_watched_through_its_style(dock, ops, bar, project):
    tiles = QgsVectorTileLayer()
    tiles.id.return_value = "t1"
    plain = MagicMock()
    plain.id.return_value = "v1"
    controller = module.UnfilterMenuController(dock)
    controller._on_layers_added([tiles, plain])
    tiles.styleChanged.connect.assert_called_once_with(controller._schedule_refresh)
    plain.styleChanged.connect.assert_not_called()  # a style change of any layer would read every layer again
    controller.teardown()


def test_a_layer_removed_can_be_watched_again_when_it_comes_back(dock, ops, bar, project):
    controller = module.UnfilterMenuController(dock)
    layer = MagicMock()
    layer.id.return_value = "n1"
    controller._on_layers_added([layer])
    controller._on_layers_removed(["n1", "unknown"])
    controller._on_layers_added([layer])  # undo of a removal: watched again
    assert layer.subsetStringChanged.connect.call_count == 2
    controller.teardown()


def test_the_dock_enabling_its_widgets_does_not_leave_the_button_on_with_nothing_filtered(ctrl, dock):
    button = dock.pushButton_action_unfilter
    ctrl.state.rows = []
    ctrl.set_dock_enabled(True)  # set_widgets_enabled_state(True) turned it on
    button.setEnabled.assert_called_with(False)
    button.setToolTip.assert_called_with("No active filter")


def test_the_dock_enabling_its_widgets_leaves_it_on_when_layers_are_filtered(ctrl, dock):
    ctrl.set_dock_enabled(True)
    dock.pushButton_action_unfilter.setEnabled.assert_called_with(True)


def test_the_dock_disabling_everything_wins_over_the_layers(ctrl, dock):
    button = dock.pushButton_action_unfilter
    ctrl.set_dock_enabled(False)
    button.setEnabled.assert_called_with(False)
    ctrl.refresh_enabled()  # a refresh of the timer, with layers filtered
    button.setEnabled.assert_called_with(False)
    ctrl.set_dock_enabled(True)
    button.setEnabled.assert_called_with(True)


def test_a_section_change_reads_the_button_again(ctrl):
    ctrl._timer.stop()  # started with the controller
    ctrl.refresh_later()
    assert ctrl._timer.isActive()
