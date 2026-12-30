# -*- coding: utf-8 -*-
"""Several features selected on the map with sync on stay selected, and listed once each (2026-11-22).

The sync from the map moves the single group to the multiple one, then shows the first feature in the
single picker (setFeature). The picker announces it through its debounced featureChanged, 300 ms later,
out of the sync: the dock took it as a pick and replaced the selection of the map with that one feature,
the layer signals blocked (5 selected fell to 1, no selectionChanged). And the multiple list stored the
ids it checked in both forms (1 and '1'): 10 selected features for 5.

The methods are extracted with ast, the plugin modules are never imported.
"""
import ast
from pathlib import Path
from types import MethodType, SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[4]


def _method(path, name, **namespace):
    tree = ast.parse((ROOT / path).read_text(encoding='utf-8'))
    node = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == name)
    namespace = {'logger': MagicMock(), **namespace}
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(ROOT / path), 'exec'), namespace)
    return namespace[name]


# --- the debounced pick of the single picker ------------------------------------------------------------------------

def _dock(group):
    layer = MagicMock(**{'getFeature.return_value': MagicMock(**{'isValid.return_value': True})})
    dock = SimpleNamespace(current_layer=layer, current_exploring_groupbox=group, _pending_feature_change_fid=1,
                           _is_layer_valid=lambda: True, _choice_layer=lambda: layer, exploring_features_changed=MagicMock(), _exploring_ctrl=None)
    dock._execute_debounced_feature_change = MethodType(
        _method('filter_mate_dockwidget.py', '_execute_debounced_feature_change'), dock)
    return dock


@pytest.fixture
def local_layer(monkeypatch):
    """counts_cheaply: a local layer, the feature is read at once."""
    import builtins
    original_import = builtins.__import__

    def fake_import(module, globals=None, locals=None, fromlist=(), level=0):
        if module.endswith('source_capability_probe'):
            return SimpleNamespace(counts_cheaply=lambda layer: True)
        return original_import(module, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, '__import__', fake_import)


@pytest.mark.parametrize('group', ['multiple_selection', 'custom_selection'])
def test_the_single_picker_set_by_the_sync_leaves_the_selection_of_another_group(local_layer, group):
    dock = _dock(group)
    dock._execute_debounced_feature_change()
    dock.exploring_features_changed.assert_not_called()
    assert dock._pending_feature_change_fid is None


def test_a_pick_in_the_single_group_still_drives_the_selection(local_layer):
    dock = _dock('single_selection')
    dock._execute_debounced_feature_change()
    dock.exploring_features_changed.assert_called_once_with(dock.current_layer.getFeature.return_value)


class _Feature:
    """A QgsFeature the picker announces: one of the layer, or none while it reads its list again."""

    def __init__(self, fid=None):
        self.fid = fid

    def id(self):
        return self.fid

    def isValid(self):
        return self.fid is not None


@pytest.mark.parametrize('announced', [_Feature(7), _Feature()])
@pytest.mark.parametrize('group, chosen', [
    ('single_selection', True), ('multiple_selection', False), ('custom_selection', False)])
def test_the_picker_connected_without_delay_chooses_in_its_own_group_only(monkeypatch, group, chosen, announced):
    """2026-12-26: two features selected on the map fell to one, once a property had changed: PropertyController
    connects the signal of the picker to this method."""
    import builtins
    original_import = builtins.__import__

    def fake_import(module, globals=None, locals=None, fromlist=(), level=0):
        if module.endswith('source_capability_probe'):
            return SimpleNamespace(counts_cheaply=lambda layer: True)
        return original_import(module, globals, locals, fromlist, level)
    monkeypatch.setattr(builtins, '__import__', fake_import)
    layer = MagicMock(**{'id.return_value': 'zones'})
    dock = MagicMock(current_layer=layer, current_exploring_groupbox=group, widgets_initialized=True,
                     _syncing_from_qgis=False, _configuring_groupbox=False, _sync_protection_until=0,
                     PROJECT_LAYERS={'zones': {}})
    dock._is_layer_truly_deleted.return_value = False
    controller = MagicMock(_dockwidget=dock, **{'get_exploring_features.return_value': ([announced], '"fid" = 7')})
    changed = _method('ui/controllers/exploring_controller.py', 'exploring_features_changed',
                      QgsFeature=_Feature, QgsVectorLayer=MagicMock)

    changed(controller, announced)

    assert controller.handle_exploring_features_result.called is chosen


# --- the features checked in the multiple list from the map ---------------------------------------------------------

Qt = SimpleNamespace(CheckState=SimpleNamespace(Checked=2, Unchecked=0))


class _Item:
    def __init__(self, fid):
        self.values = {0: f'zone {fid}', 3: fid, 4: 'True'}
        self.state = Qt.CheckState.Unchecked

    def data(self, role):
        return self.values.get(role)

    def setData(self, role, value):
        self.values[role] = value

    def checkState(self):
        return self.state

    def setCheckState(self, state):
        self.state = state


class _List:
    def __init__(self, fids):
        self.items = [_Item(fid) for fid in fids]
        self.selected_features_list = []
        self.setCheckedByFeatureIds = MethodType(
            _method('ui/widgets/custom_widgets.py', 'setCheckedByFeatureIds', Qt=Qt, QBrush=lambda color: color), self)

    def count(self):
        return len(self.items)

    def item(self, row):
        return self.items[row]

    def isTruncated(self):
        return False

    def getSearchText(self):
        return ''

    def takes_time(self, more=0):
        return False

    def setSelectedFeaturesList(self, selected):
        self.selected_features_list = selected

    def getSelectedFeaturesList(self):
        return self.selected_features_list


def test_features_checked_from_the_map_are_listed_once_each():
    layer = MagicMock(**{'id.return_value': 'zones'})
    widget = SimpleNamespace(layer=layer, list_widgets={'zones': _List([1, 2, 3, 4, 5])},
                             _name_checked=lambda checked: None, _drop_awaited=lambda: None,
                             tickedRows=lambda: [], font_by_state={state: ('font', 'color') for state in (
                                 'checked', 'checkedFiltered', 'unChecked', 'unCheckedFiltered')})
    set_checked = _method('ui/widgets/custom_widgets.py', 'setCheckedFeatureIds', Qt=Qt,
                          is_layer_valid=lambda layer: layer is not None)

    checked = set_checked(widget, [1, 2, 3, 4, 5], emit_signal=False)

    listed = widget.list_widgets['zones'].getSelectedFeaturesList()
    assert checked == 5
    assert [entry[1] for entry in listed] == [1, 2, 3, 4, 5]
    assert all(item.checkState() == Qt.CheckState.Checked for item in widget.list_widgets['zones'].items)


class _Blocked:
    def __init__(self, _widget):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_error):
        return False


def test_the_list_follows_the_filter_before_the_features_of_the_map_are_checked():
    """2026-12-26: after Unfilter the list still held what the filter had left: a feature it had left out, selected on
    the map, had no row to check."""
    layer = MagicMock(**{'id.return_value': 'zones'})
    widget = MagicMock(list_widgets={'zones': MagicMock(**{'count.return_value': 2})})
    dock = MagicMock(current_layer=layer, PROJECT_LAYERS={'zones': {'infos': {'primary_key_name': 'fid'}}},
                     widgets={'EXPLORING': {'MULTIPLE_SELECTION_FEATURES': {'WIDGET': widget}}})
    field = MagicMock(**{'name.return_value': 'fid'})
    feature = MagicMock(**{'isValid.return_value': True, 'fields.return_value': [field]})
    feature.__getitem__.return_value = 7
    sync = _method('ui/controllers/exploring_controller.py', '_sync_multiple_selection_from_qgis',
                   SignalBlocker=_Blocked)

    sync(SimpleNamespace(_dockwidget=dock), [feature], 1)

    calls = [call[0] for call in widget.method_calls]
    assert calls.index('follow_filter') < calls.index('setCheckedFeatureIds')
    widget.setCheckedFeatureIds.assert_called_once_with([7], emit_signal=False)


@pytest.mark.parametrize('said, kept, listed, read_again', [
    ('"name"', 'name', 'name', False), ('name', 'name', 'name', False), ('"name"', 'name', None, False),
    ('"kind"', 'name', 'name', True),
    ('"kind"', 'kind', 'name', True),  # another field: the project was told at once, the list was not read
    ('upper("kind")', 'upper("kind")', 'name', True), ('upper("kind")', 'upper("kind")', 'upper("kind")', False),
    ('upper("kind")', 'upper(kind)', 'upper(kind)', True), ('"name"', 'kind', 'name', True)])
def test_the_list_is_read_again_for_another_field_and_not_for_a_text_typed_above_it(said, kept, listed, read_again):
    """2026-12-26: the picker of the field says "name" where the project keeps name: the first text typed was taken for
    another field, and the list read again lost it."""
    field = SimpleNamespace(isValid=lambda: True, isField=lambda: '(' not in said)
    rows = {} if listed is None else {'zones': MagicMock(**{'getDisplayExpression.return_value': listed})}
    widget, shown_by = MagicMock(list_widgets=rows), MagicMock(**{'expression.return_value': said})
    layer = MagicMock(**{'id.return_value': 'zones'})
    dock = MagicMock(widgets_initialized=True, current_layer=layer, _syncing_from_qgis=False,
                     PROJECT_LAYERS={'zones': {'exploring': {'multiple_selection_expression': kept}}},
                     widgets={'EXPLORING': {'MULTIPLE_SELECTION_FEATURES': {'WIDGET': widget},
                                            'MULTIPLE_SELECTION_EXPRESSION': {'WIDGET': shown_by}}})
    changed = _method('ui/controllers/exploring_controller.py', 'exploring_source_params_changed',
                      QgsExpression=lambda _text: field)

    changed(SimpleNamespace(_dockwidget=dock, exploring_link_widgets=MagicMock()),
            groupbox_override='multiple_selection')

    assert widget.setDisplayExpression.called is read_again
