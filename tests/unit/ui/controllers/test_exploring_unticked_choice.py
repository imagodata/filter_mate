# -*- coding: utf-8 -*-
"""Features unticked in the multiple list are no longer the choice (2026-12-08).

EXPLORING keeps the ids ticked in the multiple list (``_last_multiple_selection_fids``) to get them
back when a reload of the widgets empties the list. The ids were saved on every list the widget
announced but an empty one: once the user had unticked every row (one by one or with De-select All),
the empty list was read as a list lost to a reload, and the saved ids were used instead. Zoom,
Identify and Filter went to the unticked features (Filter while warning that it would use ALL
features), and the reload after the filter ticked them again.

The widget announces an empty list only on a gesture of the user: it never announces the lists it
empties itself (reload, sync from the map, setCheckedFeatureIds without signal), and the empty lists
announced during a sync from the map are dropped before the saved ids are touched. Those cases still
keep the saved ids.

The methods are extracted with ast and run against recording fakes; the plugin modules are never
imported.
"""
import ast
import logging
import sys
import time
import types
from pathlib import Path
from types import MethodType, SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[4]
PACKAGE = 'fm_unticked_choice_pkg'
LOGGER = logging.getLogger('test_exploring_unticked_choice')
Qt = SimpleNamespace(CheckState=SimpleNamespace(Checked=2, Unchecked=0))


def _method(path, class_name, name, **namespace):
    tree = ast.parse((ROOT / path).read_text(encoding='utf-8'))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == class_name)
    node = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == name)
    namespace = {'logger': LOGGER, **namespace}
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(ROOT / path), 'exec'), namespace)
    return namespace[name]


class _Feature:
    def __init__(self, fid):
        self._fid = fid

    def id(self):
        return self._fid

    def isValid(self):
        return True

    def hasGeometry(self):
        return True

    def geometry(self):
        return SimpleNamespace(isEmpty=lambda: False)

    def attribute(self, _index):
        """Its key is not its id in QGIS."""
        return f'key {self._fid}'


class _Layer:
    """QgsVectorLayer stand-in: five zones, nothing selected on the map."""

    def __init__(self):
        self.features = {fid: _Feature(fid) for fid in (11, 12, 13, 14, 15)}
        self.selected, self.names = [], []

    def id(self):
        return 'zones'

    def name(self):
        return 'Zones'

    def selectedFeatures(self):
        return [self.features[fid] for fid in self.selected]

    def fields(self):
        return SimpleNamespace(indexOf=lambda name: self.names.index(name) if name in self.names else -1)

    def getFeature(self, fid):
        return self.features[fid]

    def getFeatures(self, request):
        return [self.features[fid] for fid in request.fids if fid in self.features]


class _Request:
    """QgsFeatureRequest stand-in: only the ids asked are recorded."""

    def __init__(self, expression=None):
        self.fids = []

    def setFilterFids(self, fids):
        self.fids = list(fids)
        return self


class _Rows:
    """The list of one layer in the multiple picker (its rows, which are ticked)."""

    def __init__(self, fids):
        self.fids = list(fids)
        self.ticked = set()
        self.restored = []

    def count(self):
        return len(self.fids)

    def item(self, row):
        fid = self.fids[row]
        state = Qt.CheckState.Checked if fid in self.ticked else Qt.CheckState.Unchecked
        return SimpleNamespace(checkState=lambda: state)

    def setSelectedFeaturesList(self, selected):
        self.restored.append([entry[1] for entry in selected])


class _Choice:
    """The multiple picker: what is ticked, and the list it announces (updatingCheckedItemList)."""

    def __init__(self, layer, announce):
        self.layer = layer
        self.list_widgets = {layer.id(): _Rows(layer.features)}
        self._announce = announce

    @property
    def rows(self):
        return self.list_widgets[self.layer.id()]

    def checkedItems(self):
        return [[f'zone {fid}', fid, 'font', 'brush'] for fid in self.rows.fids if fid in self.rows.ticked]

    def tick(self, *fids):
        """The user ticks rows: the widget announces the whole ticked list."""
        self.rows.ticked.update(fids)
        self._announce(self.checkedItems(), True)

    def untick(self, *fids):
        """The user unticks rows (De-select All unticks them all): same announcement."""
        self.rows.ticked.difference_update(fids or self.rows.fids)
        self._announce(self.checkedItems(), True)

    def lose_ticks(self):
        """A reload of the widget empties the list and announces nothing."""
        self.rows.ticked.clear()

    def setLayer(self, layer, layer_props=None, skip_task=False, preserve_checked=False):
        self.layer = layer

    def setDisplayExpression(self, expression, preserve_checked=False):
        pass


def _button():
    button = MagicMock()
    button.clicked.disconnect.side_effect = TypeError('not connected')
    return button


def _expression_widget():
    widget = MagicMock()
    widget.expression.return_value = 'name'
    return widget


@pytest.fixture
def dock(monkeypatch):
    """The dock and its EXPLORING controller in multiple selection, the methods of the plugin bound to them."""
    for name in (PACKAGE, f'{PACKAGE}.ui', f'{PACKAGE}.ui.controllers', f'{PACKAGE}.adapters',
                 f'{PACKAGE}.adapters.qgis', f'{PACKAGE}.infrastructure'):
        package = types.ModuleType(name)
        package.__path__ = []
        monkeypatch.setitem(sys.modules, name, package)
    probe = types.ModuleType(f'{PACKAGE}.adapters.qgis.source_capability_probe')
    probe.counts_cheaply = lambda layer: True
    monkeypatch.setitem(sys.modules, probe.__name__, probe)
    utils = types.ModuleType(f'{PACKAGE}.infrastructure.utils')
    utils.get_best_display_field = lambda layer: 'name'
    utils.is_layer_valid = lambda layer: layer is not None
    monkeypatch.setitem(sys.modules, utils.__name__, utils)

    class _QgsExpression:
        def __init__(self, expression):
            self.expression = expression

        def isField(self):
            return True

    qgis_core = types.ModuleType('qgis.core')
    qgis_core.QgsFeatureRequest = _Request
    qgis_core.QgsExpression = _QgsExpression
    monkeypatch.setitem(sys.modules, 'qgis', types.ModuleType('qgis'))
    monkeypatch.setitem(sys.modules, 'qgis.core', qgis_core)

    layer = _Layer()
    layer_props = {'infos': {'primary_key_name': 'pk'}, 'filtering': {},
                   'exploring': {'single_selection_expression': 'name', 'multiple_selection_expression': 'name',
                                 'custom_selection_expression': 'name'}}
    single = MagicMock()
    single.feature.return_value.isValid.return_value = False
    dock = SimpleNamespace(
        widgets_initialized=True, current_layer=layer, current_exploring_groupbox='multiple_selection',
        PROJECT_LAYERS={'zones': layer_props}, _syncing_from_qgis=False, _configuring_groupbox=False,
        _sync_protection_until=0, _restored_task_features=None,
        _last_multiple_selection_fids=None, _last_multiple_selection_layer_id=None,
        _update_buffer_validation=MagicMock(), _is_layer_truly_deleted=lambda layer: False,
        _is_layer_valid=lambda: True, manageSignal=MagicMock(), settingLayerVariable=MagicMock(),
        pushButton_exploring_identify=_button(), pushButton_exploring_zoom=_button(),
        pushButton_exploring_reset_layer_properties=_button(), exploring_identify_clicked=MagicMock(),
        exploring_zoom_clicked=MagicMock(), resetLayerVariableEvent=MagicMock(),
        _connect_feature_picker_layer_deletion=MagicMock(), _ensure_layer_signals_connected=MagicMock(),
        _setup_expression_widget_direct_connections=MagicMock())

    def get_exploring_features(items, identify_by_primary_key_name=False, custom_expression=None):
        fids = [item.id() if isinstance(item, _Feature) else item[1] for item in items]
        return [layer.getFeature(fid) for fid in fids], '"pk" IN ({})'.format(', '.join(map(str, fids)))

    controller = SimpleNamespace(_dockwidget=dock, get_exploring_features=get_exploring_features,
                                 handle_exploring_features_result=MagicMock(return_value=[]),
                                 _keep_line_empty=lambda picker: None)
    in_controllers = {'__package__': f'{PACKAGE}.ui.controllers', 'QgsVectorLayer': _Layer,
                      'QgsFeature': _Feature}
    for name in ('exploring_features_changed', 'get_current_features', '_get_multiple_selection_features', '_keys_of'):
        setattr(controller, name, MethodType(
            _method('ui/controllers/exploring_controller.py', 'ExploringController', name, **in_controllers), controller))
    controller.reload = MethodType(_method(
        'ui/controllers/exploring_controller.py', 'ExploringController', '_reload_exploration_widgets',
        apply_feature_picker_fetch_limit=lambda widget: None, clear_feature_picker_feature=lambda widget: None,
        **in_controllers), controller)

    in_dock = {'__package__': PACKAGE, 'Qt': Qt, 'QgsExpression': _QgsExpression, 'show_warning': MagicMock()}
    for name in ('get_current_features', '_fallback_get_current_features', '_key_index', '_known_by_id',
                 '_features_of_keys', '_say_missing'):
        setattr(dock, name, MethodType(_method('filter_mate_dockwidget.py', 'FilterMateDockWidget', name, **in_dock), dock))
    dock.tr = lambda text: text
    dock._controller_integration = SimpleNamespace(delegate_get_current_features=controller.get_current_features)
    # updatingCheckedItemList is connected to the dock's exploring_features_changed, which hands it to the controller.
    dock.choice = _Choice(layer, controller.exploring_features_changed)
    dock.widgets = {'EXPLORING': {
        'SINGLE_SELECTION_FEATURES': {'WIDGET': single},
        'MULTIPLE_SELECTION_FEATURES': {'WIDGET': dock.choice},
        'SINGLE_SELECTION_EXPRESSION': {'WIDGET': _expression_widget()},
        'MULTIPLE_SELECTION_EXPRESSION': {'WIDGET': _expression_widget()},
        'CUSTOM_SELECTION_EXPRESSION': {'WIDGET': _expression_widget()}}}
    dock.controller = controller
    dock.layer_props = layer_props
    return dock


def _chosen(dock):
    """The features Zoom, Identify and Filter act on (Filter: TaskParameterBuilder.get_and_validate_features)."""
    features, _expression = dock.get_current_features()
    return [feature.id() for feature in features]


# --- the user empties the list -------------------------------------------------------------------------------------

@pytest.mark.parametrize('untick', [
    pytest.param(lambda choice: [choice.untick(fid) for fid in (11, 12, 13)], id='row by row'),
    pytest.param(lambda choice: choice.untick(), id='De-select All'),
])
def test_features_unticked_by_the_user_are_no_longer_chosen(dock, untick):
    dock.choice.tick(11, 12, 13)
    assert _chosen(dock) == [11, 12, 13]

    untick(dock.choice)

    assert dock.choice.checkedItems() == []
    assert _chosen(dock) == []


def test_a_reload_after_the_user_emptied_the_list_ticks_nothing_again(dock):
    dock.choice.tick(11, 12, 13)
    dock.choice.untick()

    dock.controller.reload(dock.current_layer, dock.layer_props)

    assert dock.choice.rows.restored == []
    assert _chosen(dock) == []


def test_ticking_again_after_emptying_the_list_chooses_the_new_features(dock):
    dock.choice.tick(11, 12, 13)
    dock.choice.untick()
    dock.choice.tick(14)

    dock.choice.lose_ticks()

    assert _chosen(dock) == [14]


# --- the list emptied by the program keeps the choice --------------------------------------------------------------

def test_a_reload_that_empties_the_list_keeps_and_restores_the_choice(dock):
    dock.choice.tick(11, 12, 13)
    dock.choice.lose_ticks()

    dock.controller.reload(dock.current_layer, dock.layer_props)

    assert dock.choice.rows.restored == [[11, 12, 13]]
    assert _chosen(dock) == [11, 12, 13]


@pytest.mark.parametrize('during', [
    pytest.param({'_syncing_from_qgis': True}, id='sync from the map'),
    pytest.param({'_sync_protection_until': lambda: time.time() + 60}, id='protection after the sync'),
    pytest.param({'_configuring_groupbox': True}, id='group being configured'),
])
def test_an_empty_list_announced_while_the_program_fills_the_widgets_keeps_the_choice(dock, during):
    dock.choice.tick(11, 12, 13)
    dock.choice.lose_ticks()
    for name, value in during.items():
        setattr(dock, name, value() if callable(value) else value)

    dock.controller.exploring_features_changed([], True)

    for name in during:
        setattr(dock, name, {'_syncing_from_qgis': False, '_sync_protection_until': 0,
                             '_configuring_groupbox': False}[name])
    assert _chosen(dock) == [11, 12, 13]


def test_the_widget_empties_itself_without_announcing_it(monkeypatch):
    """setCheckedFeatureIds([], emit_signal=False), the silent clear of the program: no list announced."""
    layer = MagicMock(**{'id.return_value': 'zones'})
    rows = [SimpleNamespace(state=Qt.CheckState.Checked) for _ in range(3)]
    for row in rows:
        row.setCheckState = MethodType(lambda self, state: setattr(self, 'state', state), row)
    list_widget = SimpleNamespace(count=lambda: len(rows), item=lambda index: rows[index],
                                  setSelectedFeaturesList=MagicMock(), takes_time=lambda: False)
    widget = SimpleNamespace(layer=layer, list_widgets={'zones': list_widget}, items_le=MagicMock(),
                             deselect_all=MagicMock(), _emit_checked_items_update=MagicMock(),
                             updatingCheckedItemList=MagicMock(), _drop_awaited=MagicMock())
    set_checked = _method('ui/widgets/custom_widgets.py', 'QgsCheckableComboBoxFeaturesListPickerWidget',
                          'setCheckedFeatureIds', Qt=Qt, is_layer_valid=lambda layer: layer is not None)

    set_checked(widget, [], emit_signal=False)

    assert all(row.state == Qt.CheckState.Unchecked for row in rows)
    list_widget.setSelectedFeaturesList.assert_called_once_with([])
    widget.deselect_all.assert_not_called()
    widget._emit_checked_items_update.assert_not_called()
    widget.updatingCheckedItemList.emit.assert_not_called()


# --- chosen on the map, no row ticked ------------------------------------------------------------------------------

@pytest.mark.parametrize('fields, kept', [(['name', 'pk'], ['key 12', 'key 14']), (['name'], [12, 14])])
def test_what_is_taken_on_the_map_is_kept_as_the_list_knows_it(dock, fields, kept):
    """By its key: kept by its id in QGIS and read by its key, the next Filter started from other features. A layer
    whose key is no field of it is read by these ids."""
    dock.current_layer.names, dock.current_layer.selected = fields, [12, 14]

    assert _chosen(dock) == [12, 14]

    assert dock._last_multiple_selection_fids == kept


def test_a_key_the_list_could_not_hold_is_kept_as_its_row_has_it(dock):
    """NULL, of a feature added since: kept as QGIS gives it, it is no member of a set, and the list stayed empty."""
    class Null:
        __hash__ = None

        def __str__(self):
            return 'NULL'
    layer = dock.current_layer
    layer.names, layer.selected = ['pk'], [12, 13, 14]
    for fid, key in ((12, 7), (13, Null()), (14, 1.5)):
        layer.features[fid].attribute = lambda _index, key=key: key

    dock.get_current_features()

    assert dock._last_multiple_selection_fids == [7, 'NULL', 1.5]


class _Shapefile(_Layer):
    """Its key is no id of QGIS: one more. OGR answers an id with its feature even when the filter hides it."""

    def __init__(self, hidden=(), shift=1, provider='ogr'):
        super().__init__()
        self.features = {fid: _Feature(fid) for fid in range(6)}
        for fid, feature in self.features.items():
            feature.attribute = lambda _index, key=fid + shift: key
        self.names, self.hidden, self.providerType = ['pk'], hidden, lambda: provider
        self.subsetString = lambda: 'a filter' if hidden else ''

    def of_keys(self, keys):
        return [feature for fid, feature in self.features.items()
                if feature.attribute(0) in keys and fid not in self.hidden]


@pytest.mark.parametrize('made, copy, ids, asked', [
    pytest.param({}, True, [1, 2], 0, id='all shown'),
    pytest.param({'hidden': (1, 2)}, True, [1, 2], 1, id='all hidden, by Exclude'),
    pytest.param({'hidden': (1,)}, True, [1, 2], 1, id='one hidden'),
    pytest.param({'hidden': (1,)}, False, [2], 0, id='being edited: no copy'),
    pytest.param({'hidden': (1, 2), 'provider': 'postgres'}, True, [], 0, id='a database gives none of them'),
    pytest.param({'hidden': (2, 3), 'shift': 0}, True, [2, 3], 0, id='the key is the id'),
])
def test_what_is_kept_by_its_key_is_not_read_as_an_id(dock, monkeypatch, made, copy, ids, asked):
    """The next Filter started from the features beside: those whose id in QGIS was the key of the ones chosen."""
    layer, copies = _Shapefile(**made), []
    choice = types.ModuleType(f'{PACKAGE}.adapters.native_filter.choice')
    choice.key_expression = lambda name, keys, _numeric: (name, tuple(keys))
    choice.features_matching = lambda read, expression, *_listed: read.of_keys(expression[1])
    whole = types.ModuleType(f'{PACKAGE}.ui.controllers.whole_choices')
    layer.isEditable = lambda: not copy
    choices = SimpleNamespace(_copy=lambda _layer: copies.append(True) or _Shapefile())
    choices.without_filter = MethodType(_method('ui/controllers/whole_choices.py', 'WholeChoices', 'without_filter',
                                                Any=object), choices)
    whole.whole_choices = lambda _dock: choices
    parent = types.ModuleType(f'{PACKAGE}.adapters.native_filter')
    parent.__path__ = []
    for module in (parent, choice, whole):
        monkeypatch.setitem(sys.modules, module.__name__, module)
    dock.current_layer, dock._choice_layer = layer, lambda: layer
    dock._last_multiple_selection_fids, dock._last_multiple_selection_layer_id = [2, 3], 'zones'

    features, _expression = dock._fallback_get_current_features()

    assert [feature.id() for feature in features] == ids and len(copies) == asked


@pytest.mark.parametrize("delegated", [True, False])
def test_select_turned_off_is_told_to_the_field(delegated):
    """The layer is told to say nothing as its selection goes: the field of « Several » still said how many of it the
    filter hides (26/12/2026)."""
    done = []

    class Quiet:
        def __init__(self, _layer):
            pass

        def __enter__(self):
            done.append("quiet")

        def __exit__(self, *_error):
            done.append("heard")
    layer = SimpleNamespace(removeSelection=lambda: done.append("removed"), triggerRepaint=lambda: None)
    dock = SimpleNamespace(
        _coverage_action=lambda _action: False, _is_layer_valid=lambda: True, current_layer=layer,
        _controller_integration=SimpleNamespace(
            delegate_exploring_clear_selection=lambda: delegated and not done.append("removed")),
        _sync_groupbox_state_with_selecting=lambda on: done.append(on),
        refresh_selection_strip=lambda: done.append("said again"))
    _method("filter_mate_dockwidget.py", "FilterMateDockWidget", "exploring_deselect_features",
            SignalBlocker=Quiet)(dock)
    assert done == ["quiet", "removed", "heard", False, "said again"]
