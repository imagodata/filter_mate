# -*- coding: utf-8 -*-
"""What EXPLORING writes for the features chosen (get_exploring_features, the extent of a zoom), 2026-12-28.

The methods are extracted with ast; the key formatter is the real one (adapters/native_filter/choice.py).
"""
import ast
import importlib.util
import logging
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[4]
PACKAGE = 'fm_choice_expression_pkg'


class _Feature:
    def __init__(self, fid, attributes=()):
        self._fid, self._attributes = fid, dict(attributes)

    def id(self):
        return self._fid

    def isValid(self):
        return True

    def hasGeometry(self):
        return False

    def attribute(self, name):
        return self._attributes[name]  # KeyError for a name that is no field, as PyQGIS

    def attributes(self):
        return list(self._attributes.values())

    def fields(self):
        return _Fields(self._attributes)


class _Fields(list):
    def __init__(self, names):
        super().__init__(SimpleNamespace(name=lambda name=name: name) for name in names)

    def indexFromName(self, name):
        return next((index for index, field in enumerate(self) if field.name() == name), -1)

    indexOf = indexFromName


@pytest.fixture
def controller(monkeypatch):
    """The two methods, on a layer whose fields are ``names``, keyed by ``key``."""
    for name, path in ((PACKAGE, ROOT), (f'{PACKAGE}.adapters', ROOT / 'adapters'),
                       (f'{PACKAGE}.adapters.native_filter', None), (f'{PACKAGE}.adapters.qgis', None)):
        module = types.ModuleType(name)
        module.__path__ = [str(path)] if path else []
        monkeypatch.setitem(sys.modules, name, module)
    probe = types.ModuleType(f'{PACKAGE}.adapters.qgis.source_capability_probe')
    probe.counts_cheaply = lambda layer: True
    monkeypatch.setitem(sys.modules, probe.__name__, probe)
    spec = importlib.util.spec_from_file_location(f'{PACKAGE}.adapters.native_filter.choice',
                                                  ROOT / 'adapters' / 'native_filter' / 'choice.py')
    choice = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, choice)
    spec.loader.exec_module(choice)
    monkeypatch.setattr(choice, 'features_matching', lambda layer, expression: [])

    path = ROOT / 'ui' / 'controllers' / 'exploring_controller.py'
    tree = ast.parse(path.read_text(encoding='utf-8'))
    found = [node for cls in tree.body if isinstance(cls, ast.ClassDef) for node in cls.body
             if isinstance(node, ast.FunctionDef) and node.name in ('get_exploring_features', '_compute_zoom_extent_for_mode')]
    asked = []

    def expression(text):
        asked.append(text)
        return SimpleNamespace(isValid=lambda: False)
    core = sys.modules['qgis.core']
    monkeypatch.setattr(core, 'QgsExpression', expression, raising=False)
    monkeypatch.setattr(core, 'QgsRectangle', lambda: SimpleNamespace(isEmpty=lambda: True), raising=False)
    monkeypatch.setattr(core, 'QgsFeatureRequest', SimpleNamespace, raising=False)
    namespace = {'__package__': f'{PACKAGE}.ui.controllers', '__name__': f'{PACKAGE}.ui.controllers.exploring',
                 'logger': logging.getLogger('fm.test.choice'), 'QgsFeature': _Feature}
    exec(compile(ast.Module(body=found, type_ignores=[]), str(path), 'exec'), namespace)

    def make(key, names, checked=()):
        layer = SimpleNamespace(id=lambda: 'zones', fields=lambda: _Fields(names), providerType=lambda: 'ogr',
                                source=lambda: '/data/zones.shp', isValid=lambda: True, getFeature=lambda fid: _Feature(fid))
        infos = {'primary_key_name': key, 'primary_key_is_numeric': True, 'layer_provider_type': 'ogr'}
        combo = SimpleNamespace(checkedItems=lambda: list(checked))
        dock = SimpleNamespace(widgets_initialized=True, current_layer=layer, PROJECT_LAYERS={'zones': {'infos': infos}},
                               current_exploring_groupbox='multiple_selection', get_filtered_layer_extent=lambda layer: None,
                               widgets={'EXPLORING': {'MULTIPLE_SELECTION_FEATURES': {'WIDGET': combo}}})
        self = SimpleNamespace(_dockwidget=dock, _choice_layer=lambda: layer)
        return SimpleNamespace(
            choose=lambda chosen: namespace['get_exploring_features'](self, chosen, identify_by_primary_key_name=True)[1],
            zoom=lambda: namespace['_compute_zoom_extent_for_mode'](self), asked=asked)

    return make


def test_a_feature_of_a_layer_without_key_is_never_written_by_a_field_fid(controller):
    """The number of the feature was looked for in the values of a field "fid": another feature, or none."""
    chosen = controller('$id', ['fid', 'nom']).choose(_Feature(7, {'fid': 70, 'nom': 'a'}))
    assert chosen == '$id = 7'


def test_several_features_of_a_layer_without_key(controller):
    """What the filter of a file does not read: AttributeFilterExecutor lists the features chosen instead."""
    assert controller('$id', ['nom']).choose([['a', 4], ['b', 9]]) == '$id IN (4, 9)'


def test_the_name_of_the_key_of_the_features_zoomed_to(controller):
    """A quote in the name of the key ended it: the zoom went to the whole layer."""
    made = controller('a"b', ['a"b'], checked=[['x', 1], ['y', 2]])
    made.zoom()
    assert made.asked == ['"a""b" IN (1, 2)']
