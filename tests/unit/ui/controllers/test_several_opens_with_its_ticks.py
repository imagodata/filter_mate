# -*- coding: utf-8 -*-
"""« Several » opened again announces its ticked rows, as « One » its feature (26/12/2026).

They were announced under ``_configuring_groupbox``, the flag that drops what is announced: the map kept the feature
chosen in « One », and so did the band. The flag is for the group that opens by itself because several features were
just selected: what was ticked there before must not take their place."""
import ast
from pathlib import Path
from types import MethodType, SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[4]
TICKS = [["Bastille", 1, True], ["Vosges", 6, True]]
KEPT = [*reversed(TICKS), ["Louvre", 4, True]]  # in another order, and one more whose row is not there


def _method(path, class_name, name, **space):
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    owner = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == class_name)
    found = next(node for node in owner.body if isinstance(node, ast.FunctionDef) and node.name == name)
    exec(compile(ast.Module(body=[found], type_ignores=[]), path, "exec"), space)
    return space[name]


@pytest.fixture
def dock():
    """A dock that opens « Several », and what it announces."""
    made = SimpleNamespace(
        said=[], _configuring_groupbox=False, _updating_current_layer=False, _syncing_from_qgis=False,
        _configure_groupbox_common=lambda _name: {"exploring": {}}, _ensure_selection_changed_connected=MagicMock(),
        manageSignal=MagicMock(), exploring_link_widgets=MagicMock(), _update_exploring_buttons_state=MagicMock(),
        mGroupBox_exploring_multiple_selection=MagicMock())
    several = MagicMock()
    several.checkedItems.return_value = TICKS
    several.awaitsRows.return_value = False
    several.currentSelectedFeatures.return_value = several.stillTicked.return_value = KEPT
    made.widgets = {"EXPLORING": {"MULTIPLE_SELECTION_FEATURES": {"WIDGET": several}}}
    made.several = several

    def announce(rows, by_key=False):
        if not made._configuring_groupbox:  # as ExploringController.exploring_features_changed
            made.said.append((rows, by_key))
    made.exploring_features_changed = announce
    made.open = MethodType(_method("filter_mate_dockwidget.py", "FilterMateDockWidget",
                                   "_configure_multiple_selection_groupbox"), made)
    return made


def test_its_ticked_rows_are_the_choice_again(dock):
    dock.open()
    assert dock.said == [(TICKS, True)] and dock._configuring_groupbox is False


def test_a_row_on_its_way_is_not_left_out(dock):
    """Selected on the map beyond the list of a web service: its row is looked for."""
    dock.several.awaitsRows.return_value = True
    dock.open()
    assert dock.said == [(KEPT, True)]


def test_nothing_ticked_leaves_the_map_as_it_is(dock):
    dock.several.checkedItems.return_value = []
    dock.open()
    assert not dock.said


@pytest.mark.parametrize("busy", ["_configuring_groupbox", "_updating_current_layer", "_syncing_from_qgis"])
def test_it_says_nothing_when_another_one_says_what_is_chosen(dock, busy):
    """Features just selected, a change of layer, the selection of the map."""
    setattr(dock, busy, True)
    dock.exploring_features_changed = lambda *_args: dock.said.append("anything")
    dock.open()
    assert not dock.said and getattr(dock, busy) is True


def _handled(dock, count, configure):
    """« One » is handed ``count`` features: the group that opens for them, and the state of the flag meanwhile."""
    dock.widgets_initialized, dock.current_layer = True, MagicMock()
    dock.current_exploring_groupbox = "single_selection"
    dock.pushButton_checkable_exploring_selecting = dock.pushButton_checkable_exploring_tracking = MagicMock(
        **{"isChecked.return_value": False})
    dock._force_exploring_groupbox_exclusive = MagicMock()
    groups = {}
    exec((ROOT / "ui/controllers/selection_modes.py").read_text(encoding="utf-8").split("def select_quietly")[0]
         .split("from __future__ import annotations")[-1], groups)
    controller = SimpleNamespace(_dockwidget=dock, _note_selection_for_strip=MagicMock(), _configure_groupbox=configure,
                                 _has_the_map=lambda: True)
    handle = _method("ui/controllers/exploring_controller.py", "ExploringController",
                     "handle_exploring_features_result", logger=MagicMock(),
                     group_for_count=groups["group_for_count"])
    return handle(controller, [MagicMock() for _ in range(count)], "", {"exploring": {}})


def test_several_opened_for_features_just_selected_does_not_put_the_old_ticks_back(dock):
    opened = []

    def configure(group):
        opened.append((group, dock._configuring_groupbox))
        dock.open()
    assert len(_handled(dock, 3, configure)) == 3
    assert opened == [("multiple_selection", True)] and not dock.said and dock._configuring_groupbox is False


@pytest.mark.parametrize("held", [False, True])
def test_the_flag_is_as_before_even_when_the_group_does_not_open(dock, held):
    configure = MagicMock(side_effect=RuntimeError("the list was deleted"))
    dock._configuring_groupbox = held
    _handled(dock, 2, configure)
    configure.assert_called_once_with("multiple_selection")
    assert dock._configuring_groupbox is held
