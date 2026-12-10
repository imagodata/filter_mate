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
    state = SimpleNamespace(rows=[ROW1, ROW2], last=[], open=True, target=True)
    monkeypatch.setattr(controller, "_rows", lambda: list(state.rows))
    monkeypatch.setattr(controller, "_last_turn_ids", lambda: list(state.last))
    monkeypatch.setattr(controller, "_filtering_open", lambda: state.open)
    monkeypatch.setattr(controller, "_target_filtered", lambda rows=None: state.target)
    controller.state = state
    yield controller
    controller.teardown()


def _labels(menu):
    return [action.text() for action in menu.actions() if action.text()]


def _action(menu, text):
    return next(action for action in menu.actions() if action.text() == text or action.text().startswith(text))


# --- the click -------------------------------------------------------------------------------------------------------

def test_legacy_case_lets_the_task_run(ctrl):  # FILTERING open, target filtered, 2 layers
    assert ctrl.handle_click() is False


def test_the_choice_of_a_click_is_read_without_acting(ctrl, ops, monkeypatch):
    """Friction 15: the tooltip says what a click would do; reading it does nothing."""
    opened = []
    monkeypatch.setattr(ctrl, "_popup", lambda rows: opened.append(rows))
    assert ctrl.choice() == (module.UnfilterMode.LEGACY, [ROW1.name, ROW2.name])
    ctrl.state.open = False
    assert ctrl.choice() == (module.UnfilterMode.MENU, [ROW1.name, ROW2.name])
    ctrl.state.rows = [ROW1]
    assert ctrl.choice() == (module.UnfilterMode.DIRECT, [ROW1.name])
    ctrl.state.rows = []
    assert ctrl.choice() == (module.UnfilterMode.NONE, [])
    assert opened == [] and not ops.clear_filters.called


def test_single_layer_unfilters_directly(ctrl, ops):  # 1 layer, FILTERING closed
    ctrl.state.rows, ctrl.state.open, ctrl.state.target = [ROW1], False, False
    assert ctrl.handle_click() is True
    ops.clear_filters.assert_called_once_with(["id1"])


def test_several_layers_with_the_panel_closed_open_the_bubble(ctrl, ops, monkeypatch):
    opened = []
    monkeypatch.setattr(ctrl, "_popup", lambda rows: opened.append(rows))
    ctrl.state.open = False
    assert ctrl.handle_click() is True
    assert opened == [[ROW1, ROW2]]
    ops.clear_filters.assert_not_called()


def test_the_panel_open_on_a_target_not_filtered_opens_the_bubble(ctrl, monkeypatch):
    opened = []
    monkeypatch.setattr(ctrl, "_popup", lambda rows: opened.append(rows))
    ctrl.state.target = False
    assert ctrl.handle_click() is True and opened == [[ROW1, ROW2]]


def test_nothing_filtered_takes_the_click_says_so_and_greys(ctrl, ops, dock, bar):
    ctrl.state.rows = []
    assert ctrl.handle_click() is True
    ops.clear_filters.assert_not_called()
    assert bar.said == [("info", "No active filter")]
    dock.pushButton_action_unfilter.setEnabled.assert_called_with(False)


def test_an_error_while_deciding_leaves_the_historical_path(ctrl, monkeypatch):
    def broken():
        raise RuntimeError("layer gone")
    monkeypatch.setattr(ctrl, "_rows", broken)
    assert ctrl.handle_click() is False


def test_right_click_forces_the_bubble_even_when_the_target_is_obvious(ctrl, monkeypatch):
    opened = []
    monkeypatch.setattr(ctrl, "_popup", lambda rows: opened.append(rows))
    ctrl.show_menu()
    assert opened == [[ROW1, ROW2]]


def test_right_click_with_one_layer_still_opens_the_bubble(ctrl, monkeypatch):
    opened = []
    monkeypatch.setattr(ctrl, "_popup", lambda rows: opened.append(rows))
    ctrl.state.rows = [ROW1]
    ctrl.show_menu(QtCore.QPoint(1, 1))
    assert opened == [[ROW1]]


def test_right_click_with_nothing_filtered_opens_nothing(ctrl, monkeypatch, dock, bar):
    opened = []
    monkeypatch.setattr(ctrl, "_popup", lambda rows: opened.append(rows))
    ctrl.state.rows = []
    ctrl.show_menu()
    assert opened == []
    dock.pushButton_action_unfilter.setEnabled.assert_called_with(False)
    assert bar.said == [("info", "No active filter")]  # as a left click says it (review 2026-12-01)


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
    assert bar.said == [("info", "No active filter")]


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


def test_filtering_open_needs_the_section_shown_and_open(dock, ops, bar, project):
    """FILTERING is a page of the lower stack: ``is_open`` knows the upper pages only (smoke, 2026-12-01)."""
    controller = module.UnfilterMenuController(dock)
    sections = dock._fm_sections
    sections.detached = set()
    sections.section_shown.return_value, sections.bottom_key.return_value = True, "filtering"
    assert controller._filtering_open() is True
    sections.bottom_key.return_value = "exporting"
    assert controller._filtering_open() is False
    sections.bottom_key.return_value = None
    assert controller._filtering_open() is False
    sections.section_shown.return_value, sections.bottom_key.return_value = False, "filtering"
    assert controller._filtering_open() is False
    dock._fm_sections = None
    assert controller._filtering_open() is False
    controller.teardown()


def test_filtering_open_in_its_own_panel_needs_it_on_screen(dock, ops, bar, project):
    controller = module.UnfilterMenuController(dock)
    sections = dock._fm_sections
    sections.detached = {"filtering"}
    sections.section_shown.return_value = True
    page = dock.FILTERING
    page.isVisible.return_value = True
    page.visibleRegion.return_value.isEmpty.return_value = False
    assert controller._filtering_open() is True
    page.visibleRegion.return_value.isEmpty.return_value = True  # behind another tab
    assert controller._filtering_open() is False
    page.isVisible.return_value = False
    page.visibleRegion.return_value.isEmpty.return_value = False
    assert controller._filtering_open() is False
    controller.teardown()


def test_filtering_open_without_sections_is_false(ops, bar, project):
    controller = module.UnfilterMenuController(SimpleNamespace(pushButton_action_unfilter=MagicMock()))
    assert controller._filtering_open() is False
    controller.teardown()


def test_target_filtered_by_its_own_subset(dock, ops, bar, project):
    controller = module.UnfilterMenuController(dock)
    dock.current_layer = MagicMock()
    dock.current_layer.subsetString.return_value = "x = 1"
    assert controller._target_filtered() is True
    controller.teardown()


def test_target_filtered_through_a_layer_to_filter(dock, ops, bar, project):
    controller = module.UnfilterMenuController(dock)
    dock.current_layer = MagicMock()
    dock.current_layer.id.return_value = "src"
    dock.current_layer.subsetString.return_value = ""
    dock.PROJECT_LAYERS = {"src": {"filtering": {"layers_to_filter": ["other", "id2"]}}}
    ops.filter_state.return_value = [_state(ROW2)]
    assert controller._target_filtered() is True
    ops.filter_state.return_value = [_state(ROW3)]
    assert controller._target_filtered() is False
    controller.teardown()


def test_target_not_filtered_without_a_current_layer(dock, ops, bar, project):
    controller = module.UnfilterMenuController(dock)
    assert controller._target_filtered() is False
    controller.teardown()


def test_a_derived_current_layer_counts_as_filtered(dock, ops, bar, project):
    controller = module.UnfilterMenuController(dock)
    dock.current_layer = SimpleNamespace(id=lambda: "r1")  # a raster: no subsetString
    ops.filter_state.return_value = [_state(RASTER)]
    assert controller._target_filtered() is True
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
    ops.clear_filters.assert_called_once_with(["id7", "id1", "id2"])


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
    ops.clear_filters.assert_called_once_with(["id1", "id2"])


def test_last_agent_request_unfilters_those_layers_only(ctrl, ops):
    menu = ctrl._build_menu(rows=[ROW1, ROW2, ROW3], last=["id3", "id1"])
    _action(menu, "Last agent request").trigger()
    ops.clear_filters.assert_called_once_with(["id1", "id3"])


def test_the_selection_is_the_boxes_checked(ctrl, ops):
    menu = ctrl._build_menu(rows=[ROW1, ROW2, ROW3], last=[])
    _action(menu, "L2").setChecked(False)
    _action(menu, "Unfilter the selection").trigger()
    ops.clear_filters.assert_called_once_with(["id1", "id3"])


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
        ops.clear_filters.assert_called_once_with(["id1", "id2"])
    finally:
        menu.close()


def test_popup_dresses_the_menu_and_opens_it_under_the_button(ctrl, monkeypatch):
    seen = {}
    menu = MagicMock()
    monkeypatch.setattr(ctrl, "_build_menu", lambda rows, last, parent=None: seen.update(rows=rows, parent=parent) or menu)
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
