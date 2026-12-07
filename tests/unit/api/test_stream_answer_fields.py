# -*- coding: utf-8 -*-
"""What ``layer_statistics`` and ``field_values`` answer for a web service layer fits the type the accessor builds (2026-11-30).

A WFS layer left on its service (mode stream, 10,106 features) is read in its area, and the answer of
``adapters/public_api/introspection`` says which: ``area`` (and, for the values, ``features_read``, ``complete`` and
``note``). ``LayerStatistics`` and ``FieldValues`` held none of them: the statistics were computed, then the agent read
"Unexpected error in QGIS" (``TypeError: LayerStatistics.__init__() got an unexpected keyword argument 'area'``), in a
real take of 2026-11-30. Same family as test_processing_answer_fields.py.
"""
import ast
import dataclasses
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _accessor():
    name = "fm_stream_answer_accessor"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, ROOT / "filtermate_api" / "accessors" / "results.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _keys_of(function_name):
    """The string keys the function puts in a dict: ``answer['k'] = ...`` and the keys of the dict literals."""
    source = (ROOT / "adapters" / "public_api" / "introspection.py").read_text(encoding="utf-8")
    function = next(node for node in ast.parse(source).body
                    if isinstance(node, ast.FunctionDef) and node.name == function_name)
    keys = set()
    for node in ast.walk(function):
        if isinstance(node, ast.Dict):
            keys |= {key.value for key in node.keys if isinstance(key, ast.Constant) and isinstance(key.value, str)}
        if (isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store)
                and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str)):
            keys.add(node.slice.value)
    return keys


def _fields(cls):
    return {item.name for item in dataclasses.fields(cls)}


def test_every_key_of_field_values_is_a_field_of_the_type():
    keys = _keys_of("field_values")
    assert {"area", "features_read", "complete", "note", "layer_name", "values"} <= keys, keys
    assert keys <= _fields(_accessor().FieldValues), sorted(keys - _fields(_accessor().FieldValues))


def test_every_key_of_layer_statistics_is_a_field_of_the_type():
    # "value" is a key of each group of the answer, not of the answer.
    keys = _keys_of("layer_statistics") - {"value"}
    assert {"area", "layer_name", "feature_count", "statistics", "groups"} <= keys, keys
    assert keys <= _fields(_accessor().LayerStatistics), sorted(keys - _fields(_accessor().LayerStatistics))


def test_the_answers_of_the_other_reads_still_fit_their_types():
    accessor = _accessor()
    for function_name, cls in (("describe_layer", accessor.LayerDetails), ("preview_filter", accessor.FilterPreview),
                               ("_preview_in_area", accessor.FilterPreview)):
        assert _keys_of(function_name) <= _fields(cls), (function_name, sorted(_keys_of(function_name) - _fields(cls)))


def test_the_statistics_of_a_stream_are_built_with_their_area():
    statistics = _accessor().LayerStatistics(**{
        "layer_name": "Parcelles", "field": "contenance", "measure": "", "unit": "", "ellipsoid": "",
        "selected_only": False, "feature_count": 1399,
        "area": "the area the layer is cut to", "statistics": {"count": 1399, "sum": 12.5}})
    assert statistics.area == "the area the layer is cut to"
    assert _accessor().LayerStatistics(layer_name="x", field="").area == ""


def test_the_values_of_a_stream_are_built_with_what_was_read():
    values = _accessor().FieldValues(**{
        "layer_name": "Parcelles", "field": "code_dep", "values": ["04"], "truncated": False,
        "area": "the area the layer is cut to", "features_read": 1399, "complete": False,
        "note": "read from the first 10,000 features"})
    assert values.features_read == 1399 and values.complete is False
    assert _accessor().FieldValues(layer_name="x", field="y").complete is True
