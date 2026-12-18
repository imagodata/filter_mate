# -*- coding: utf-8 -*-
"""A single picker emptied by hand is no longer the choice (2026-12-08, E2 of the audit of that day).

The picker of the single selection has an empty row at the top of its list (``setAllowNull(True)``). Chosen, the
picker announces no feature. The dock dropped that announcement, and the feature saved to survive a reload of the
widgets (``_last_single_selection_fid``) was then read as the choice of an empty picker: zoom, identify and filter
went to the feature the user had just let go, and the reload after a filter showed it again (seen in QGIS 3.44).

"No feature" is announced without a gesture too, and none of these is the user emptying the picker:

- the program empties the picker when another layer is chosen (``clear_feature_picker_feature``);
- a feature set by program that the list has not read yet (a sync from the map, the feature put back after a
  filter) is announced as no feature at once, and read 100 ms later, or much later on a slow source;
- QGIS selects the empty row by itself when it first reads a list.

The methods are extracted with ast and run against recording fakes; the plugin modules are never imported.
"""
import ast
import builtins
import logging
from pathlib import Path
from types import MethodType, SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
LOGGER = logging.getLogger('test_single_picker_emptied')
NULL = 'NULL'  # QgsApplication.nullRepresentation(): the text of the empty row


class _Feature:
    """QgsFeature stand-in: one with no id is the "no feature" a picker announces."""

    def __init__(self, fid=None):
        self._fid = fid

    def id(self):
        return self._fid

    def isValid(self):
        return self._fid is not None


class _Layer:
    def __init__(self, name='zones'):
        self._name = name

    def id(self):
        return self._name

    def getFeature(self, fid):
        return _Feature(fid)


class _Picker:
    """QgsFeaturePickerWidget stand-in: the feature it shows, and the text of the current row of its list."""

    def __init__(self, shown=None, row=NULL, combo=True):
        self.shown, self.row, self.combo = _Feature(shown), row, combo

    def feature(self):
        return self.shown

    def findChild(self, kind):
        return SimpleNamespace(currentIndex=lambda: 0, itemText=lambda index: self.row) if self.combo else None


def _import(module, globals=None, locals=None, fromlist=(), level=0):
    if module.endswith('qgis.core'):
        return SimpleNamespace(QgsFeature=_Feature)
    if module.endswith('source_capability_probe'):
        return SimpleNamespace(counts_cheaply=lambda layer: True)
    return builtins.__import__(module, globals, locals, fromlist, level)


def _functions(*names):
    """Functions of ui/widgets/custom_widgets.py, with the two names of QGIS they read."""
    path = ROOT / 'ui' / 'widgets' / 'custom_widgets.py'
    tree = ast.parse(path.read_text(encoding='utf-8'))
    body = [node for node in tree.body
            if (isinstance(node, ast.FunctionDef) and node.name in names)
            or (isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', '') == '_FID_NULL')]
    namespace = {'logger': LOGGER, 'QComboBox': object,
                 'QgsApplication': SimpleNamespace(nullRepresentation=lambda: NULL)}
    exec(compile(ast.Module(body=body, type_ignores=[]), str(path), 'exec'), namespace)
    return [namespace[name] for name in names]


def _method(path, class_name, name, **names):
    tree = ast.parse((ROOT / path).read_text(encoding='utf-8'))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == class_name)
    node = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == name)
    namespace = {'__builtins__': dict(vars(builtins), __import__=_import), 'logger': LOGGER, **names}
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(ROOT / path), 'exec'), namespace)
    return namespace[name]


@pytest.fixture
def dock():
    """The dock as its two handlers of the picker see it: announce (featureChanged), then after_delay (300 ms)."""
    picker = _Picker()
    dock = SimpleNamespace(
        current_layer=_Layer(), current_exploring_groupbox='single_selection', picker=picker,
        mFeaturePickerWidget_exploring_single_selection=picker, _syncing_from_qgis=False,
        _exploring_ctrl=SimpleNamespace(single_selection_emptied=MagicMock()),
        _feature_picker_debounce_timer=MagicMock(), _pending_feature_change_fid=None,
        _is_layer_valid=lambda: True, exploring_features_changed=MagicMock())
    dock._choice_layer = lambda: dock.current_layer
    names = dict(zip(('feature_picker_is_empty',), _functions('feature_picker_is_empty')))
    for name, method in (('announce', '_debounced_exploring_features_changed'),
                         ('after_delay', '_execute_debounced_feature_change')):
        function = _method('filter_mate_dockwidget.py', 'FilterMateDockWidget', method, **names)
        setattr(dock, name, MethodType(function, dock))
    return dock


def emptied(dock):
    return dock._exploring_ctrl.single_selection_emptied


# --- the dock: what the picker announces ----------------------------------------------------------------------------

def test_the_empty_row_chosen_in_the_picker_is_told_to_the_controller(dock):
    dock.announce(_Feature())
    dock.after_delay()
    emptied(dock).assert_called_once_with()
    dock.exploring_features_changed.assert_not_called()
    dock.after_delay()  # said once
    emptied(dock).assert_called_once_with()


def test_a_feature_chosen_before_the_delay_ends_is_the_choice(dock):
    dock.announce(_Feature())
    dock.picker.shown, dock.picker.row = _Feature(7), 'east_a'
    dock.announce(_Feature(7))
    dock.after_delay()
    emptied(dock).assert_not_called()
    assert [call.args[0].id() for call in dock.exploring_features_changed.call_args_list] == [7]


def test_a_picker_that_shows_a_feature_again_was_not_emptied(dock):
    dock.announce(_Feature())
    dock.picker.shown, dock.picker.row = _Feature(7), 'east_a'  # read by QGIS since, or put back without a word
    dock.after_delay()
    emptied(dock).assert_not_called()


def test_a_feature_the_list_has_still_to_read_is_not_an_empty_picker(dock):
    dock.announce(_Feature())  # setFeature(7) by program: 7 is not in the list yet
    dock.picker.row = '(7)'    # and the source is slow: still not read when the delay ends
    dock.after_delay()
    emptied(dock).assert_not_called()


def test_no_feature_announced_during_a_sync_from_the_map_tells_nothing(dock):
    dock._syncing_from_qgis = True
    dock.announce(_Feature())
    dock._syncing_from_qgis = False
    dock.after_delay()
    emptied(dock).assert_not_called()


def test_no_feature_announced_for_a_layer_that_is_no_longer_the_current_one_tells_nothing(dock):
    dock.announce(_Feature())
    dock.current_layer = _Layer('other')
    dock.after_delay()
    emptied(dock).assert_not_called()


@pytest.mark.parametrize('group', ['multiple_selection', 'custom_selection', None])
def test_the_picker_chooses_nothing_while_its_group_is_not_the_active_one(dock, group):
    dock.current_exploring_groupbox = group
    dock.announce(_Feature())
    dock.after_delay()
    emptied(dock).assert_not_called()


def test_the_picker_emptied_then_another_group_opened_is_still_told(dock):
    dock.announce(_Feature())
    dock.current_exploring_groupbox = 'multiple_selection'  # within the delay
    dock.after_delay()
    emptied(dock).assert_called_once_with()


def test_the_read_of_the_feature_picked_just_before_is_cancelled(dock):
    """On a web service the feature picked is read in a task: delivered after the picker was emptied, it was the
    choice again."""
    dock._debounced_feature_query = SimpleNamespace(cancel=MagicMock())
    dock.announce(_Feature())
    dock.after_delay()
    dock._debounced_feature_query.cancel.assert_called_once_with()
    emptied(dock).assert_called_once_with()


# --- the picker: emptied by the program, empty or still reading -----------------------------------------------------

class _Signalling:
    """A picker that announces what it is set to, unless its signals are blocked."""

    def __init__(self, blocked=False):
        self.blocked, self.set_to, self.announced = blocked, [], []

    def blockSignals(self, blocked):
        was, self.blocked = self.blocked, blocked
        return was

    def setFeature(self, fid):
        self.set_to.append(fid)
        if not self.blocked:
            self.announced.append(fid)


@pytest.mark.parametrize('blocked', [False, True])
def test_the_program_empties_the_picker_without_a_word(blocked):
    picker = _Signalling(blocked)
    _functions('clear_feature_picker_feature')[0](picker)
    assert picker.set_to == [-(2 ** 63)] and picker.announced == []
    assert picker.blocked is blocked  # left as it was


@pytest.mark.parametrize('picker, empty', [
    (_Picker(), True),                       # the empty row
    (_Picker(shown=7, row='east_a'), False),  # a feature
    (_Picker(row='(7)'), False),              # a feature set by program, the list has still to read it
    (_Picker(row=''), False),                 # a text typed that finds nothing
    (_Picker(combo=False), False),
])
def test_a_picker_is_empty_on_the_empty_row_of_its_list_only(picker, empty):
    assert _functions('feature_picker_is_empty')[0](picker) is empty


# --- the controller: nothing is chosen any more ---------------------------------------------------------------------

def _controller(saved=(7, 'zones'), group='single_selection'):
    dock = SimpleNamespace(current_layer=_Layer(), current_exploring_groupbox=group, _exploring_cache=MagicMock(),
                           _last_single_selection_fid=saved[0], _last_single_selection_layer_id=saved[1])
    controller = SimpleNamespace(_dockwidget=dock, exploring_features_changed=MagicMock(return_value=[]))
    method = _method('ui/controllers/exploring_controller.py', 'ExploringController', 'single_selection_emptied')
    controller.emptied = MethodType(method, controller)
    return controller, dock


def saved(dock):
    return dock._last_single_selection_fid, dock._last_single_selection_layer_id


def test_the_feature_saved_for_the_picker_is_forgotten_and_the_empty_choice_handled():
    controller, dock = _controller()
    assert controller.emptied() == []
    assert saved(dock) == (None, None)
    dock._exploring_cache.invalidate.assert_called_once_with('zones', 'single_selection')
    controller.exploring_features_changed.assert_called_once_with([])


def test_the_empty_row_selected_while_nothing_was_chosen_changes_no_choice():
    """QGIS selects the empty row by itself when it first reads a list: handled as a choice emptied, it took the
    selection of the map away (Select features on)."""
    controller, dock = _controller(saved=(None, None))
    assert controller.emptied() == []
    dock._exploring_cache.invalidate.assert_called_once_with('zones', 'single_selection')
    controller.exploring_features_changed.assert_not_called()


def test_the_feature_saved_is_forgotten_when_another_group_was_opened_since():
    controller, dock = _controller(group='multiple_selection')
    controller.emptied()
    assert saved(dock) == (None, None)
    controller.exploring_features_changed.assert_not_called()  # the choice of the active group is another


def test_the_feature_saved_for_another_layer_is_kept():
    controller, dock = _controller(saved=(7, 'other'))
    controller.emptied()
    assert saved(dock) == (7, 'other')
    controller.exploring_features_changed.assert_not_called()
