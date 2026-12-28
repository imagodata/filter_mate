# -*- coding: utf-8 -*-
"""
Source-layer key list of the selected features (2026-10-17).

A layer without a unique key field is registered with the pseudo key '$id'
(filtermate_core.domain.stable_key). AttributeFilterExecutor.build_feature_id_expression
read ``feature['fid']`` (KeyError on a Shapefile / memory layer); it now uses
the feature ids (``FID`` in OGR SQL, ``$id`` for the providers whose subset is
a QGIS expression), refuses a key list on a web service / virtual layer
keyed by feature id and beyond the web-service limit (the refusal is kept in
``last_refusal`` for the message bar), splits Oracle lists by 1000 and writes
QGIS-expression literals where the subset is one. Methods extracted with ast
(the module needs the plugin package).
"""
import ast
import importlib.util
import logging
import re
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from typing import List, Optional, Tuple

import pytest

from filtermate_core.domain.layer_facts import name_of, provider_key_of
from filtermate_core.filter.sql_quotes import has_comparison_operator, mask_quoted

pytestmark = pytest.mark.unit

_PATH = Path(__file__).resolve().parents[4] / "core" / "tasks" / "executors" / "attribute_filter_executor.py"
WFS_URI = "typename='ADMINEXPRESS-COG.LATEST:commune' url='https://data.geopf.fr/wfs/ows'"


class _Expression:
    """QgsExpression, for what process_qgis_expression asks."""

    def __init__(self, text=""):
        self.text = text

    def isField(self):
        return False

    def isValid(self):
        return True

    def referencedColumns(self):
        return set(re.findall(r'"((?:[^"]|"")+)"', self.text))

    def isFieldEqualityExpression(self, text):
        return False, None


def _executor_class():
    tree = ast.parse(_PATH.read_text(encoding="utf-8"))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "AttributeFilterExecutor")
    cls.body = [item for item in cls.body if isinstance(item, ast.FunctionDef)
                and item.name in ("build_feature_id_expression", "_key_to_list", "_key_list_refusal", "_is_file",
                                  "process_qgis_expression", "_chooses_by_lost_key", "_is_unread_by_file",
                                  "_compared_list_refusal")]
    patterns = [node for node in tree.body if isinstance(node, ast.Assign) and node.targets[0].id.endswith("_RE")]
    nodes = patterns + [node for node in tree.body if isinstance(node, ast.FunctionDef)] + [cls]
    namespace = {"__name__": "core.tasks.executors._fm_test_fid_key", "__package__": "core.tasks.executors",
                 "logger": logging.getLogger("fm.test.fid_key"), "PROVIDER_POSTGRES": "postgresql",
                 "PROVIDER_SPATIALITE": "spatialite", "QgsExpression": _Expression, "re": re,
                 "has_comparison_operator": has_comparison_operator, "mask_quoted": mask_quoted, "List": List, "Optional": Optional, "Tuple": Tuple, "QgsFeature": object,
                 "provider_key_of": provider_key_of, "name_of": name_of}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(_PATH), "exec"), namespace)
    return namespace["AttributeFilterExecutor"]


Executor = _executor_class()


class _Feature:
    def __init__(self, fid, attributes=None):
        self._fid, self._attributes = fid, attributes or {}

    def id(self):
        return self._fid

    def __getitem__(self, name):
        return self._attributes[name]


class _Null:
    def isNull(self):
        return True


class _Fields(list):
    """The fields of a layer, by their names; those of ``computed`` are virtual."""

    def __init__(self, names, computed=()):
        super().__init__(SimpleNamespace(name=lambda name=name: name, isNumeric=lambda: False, typeName=lambda: "String")
                         for name in names)
        self.computed = computed

    def at(self, index):
        return self[index]

    def indexOf(self, name):
        return next((index for index, field in enumerate(self) if field.name() == name), -1)

    lookupField = indexOf

    def fieldOrigin(self, index):
        return 4 if self[index].name() in self.computed else 1  # QgsFields.OriginExpression, OriginProvider


def _executor(provider, source, provider_type, field_names, primary_key="$id"):
    fields = _Fields(field_names)
    layer = SimpleNamespace(providerType=lambda: provider, source=lambda: source, name=lambda: "communes",
                            fields=lambda: fields, id=lambda: "communes_1", subsetString=lambda: "",
                            primaryKeyAttributes=lambda: [],
                            dataProvider=lambda: SimpleNamespace(storageType=lambda: "ESRI Shapefile"),
                            getFeatures=lambda request=None: iter(()))
    executor = Executor()
    vars(executor).update(native_origins={}, _native_subset=lambda expression: None,
                          _convert_to_spatialite=lambda expression: expression)
    vars(executor).update(layer=layer, provider_type=provider_type, primary_key=primary_key, table_name=None,
                          old_subset=None, combine_operator=None, field_names=list(field_names))
    return executor


def build(executor, features, is_numeric):
    return executor.build_feature_id_expression(features, is_numeric=is_numeric)


@pytest.fixture(autouse=True)
def probe(monkeypatch):
    """The real adapters.qgis.source_capability_probe, by the name the method imports it under outside the plugin."""
    monkeypatch.setattr(sys.modules["qgis.PyQt.QtCore"], "QCoreApplication",
                        SimpleNamespace(translate=lambda context, text: text))
    name = "adapters.qgis.source_capability_probe"
    spec = importlib.util.spec_from_file_location(name, _PATH.parents[3] / "adapters" / "qgis" / "source_capability_probe.py")
    module = importlib.util.module_from_spec(spec)
    for package in ("adapters", "adapters.qgis", "adapters.backends", "adapters.backends.ogr"):
        stub = types.ModuleType(package)
        stub.__path__ = [str(_PATH.parents[3].joinpath(*package.split(".")))]
        monkeypatch.setitem(sys.modules, package, stub)
    monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(sys.modules["adapters.qgis"], "source_capability_probe", module, raising=False)
    monkeypatch.delitem(sys.modules, "adapters.backends.ogr.expression_builder", raising=False)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("primary_key", ["$id", "fid"])
def test_shapefile_without_key_lists_its_feature_ids(primary_key):
    executor = _executor("ogr", "/data/communes.shp", "ogr", ["nom", "population"], primary_key)
    assert build(executor, [_Feature(4), _Feature(9)], is_numeric=True) == "FID IN (4, 9)"


def _file(storage, field_names, primary_key="$id", rows=(), computed=(), declared=()):
    """The executor of a file read by OGR: its storage type, its fields, its rows, whether it declares a key."""
    executor = _executor("ogr", "/data/communes", "ogr", field_names, primary_key)
    fields = _Fields(field_names, computed)
    executor.layer.fields = lambda: fields
    executor.layer.dataProvider = lambda: SimpleNamespace(storageType=lambda: storage)
    executor.layer.primaryKeyAttributes = lambda: list(declared)
    executor.layer.getFeatures = lambda request=None: iter(rows)
    return executor


@pytest.mark.parametrize("storage, field_names, expected", [
    ("ESRI Shapefile", ["fid", "nom"], "FID IN (4, 9)"),   # 2026-12-27: fid IN (4, 9) read the field "fid"
    ("GeoJSON", ["FID", "nom"], "hides the number"),       # nothing reads the feature id there
    ("GPKG", ["nom"], "No field tells them apart"),        # a view: "fid" is the text 'fid' to SQLite
])
def test_features_chosen_in_a_file_without_key(storage, field_names, expected):
    executor = _file(storage, field_names, rows=[dict.fromkeys(field_names, 1)] * 2)
    expression = build(executor, [_Feature(4), _Feature(9)], is_numeric=True)
    if expected.startswith("FID"):
        assert expression == expected and not getattr(executor, "last_refusal", "")
    else:
        assert expression is None and expected in executor.last_refusal


@pytest.mark.parametrize("storage, field_names, computed, rows, expected", [
    # the id of a feature copied, then saved: the number of each one instead (2026-12-28)
    ("ESRI Shapefile", ["id", "nom"], (), [(5, "a"), (5, "b")], "FID IN (4)"),
    ("ESRI Shapefile", ["id", "nom"], (), [(5, "a"), (6, "b")], '"id" IN (5)'),
    # a virtual field "fid", taken for the key by a version before this one
    ("ESRI Shapefile", ["fid", "nom"], ("fid",), [(5, "a"), (6, "b")], "FID IN (4)"),
    # another field tells them apart
    ("GPKG", ["id", "code_id"], (), [(5, "a"), (5, "b")], "\"code_id\" IN ('a')"),
])
def test_the_key_kept_for_a_file_is_proven_again(storage, field_names, computed, rows, expected):
    rows = [dict(zip(field_names, row)) for row in rows]
    executor = _file(storage, field_names, primary_key=field_names[0], rows=rows, computed=computed)
    assert build(executor, [_Feature(4, rows[0])], is_numeric=True) == expected


@pytest.mark.parametrize("storage", ["ESRI Shapefile", "GPKG"])
@pytest.mark.parametrize("expression, kept", [
    ('$id IN (4, 9)', False),            # « Several » and the panels, for a layer without a key
    ('($id = 4)', False),
    ('$area > 100', False),
    ('"nom" = @layer_name', False),
    ('"size" > 3', False),               # a virtual field
    ('"nom" = \'$id\'', True),
    ('"nom" IN (\'a\', \'b\')', True),
    ('"id" IN (5)', False),              # the key of the layer, repeated since
    ('"id" > 4', True),                  # ... in a condition, which chooses nothing by it
])
def test_an_expression_the_file_does_not_read_is_left_to_the_features_chosen(storage, expression, kept):
    """2026-12-28: a view of a GeoPackage without a key was left empty, without a word, by « Several »."""
    rows = [{"id": 5, "nom": "a"}] * 2
    executor = _file(storage, ["id", "nom", "size"], primary_key="id", rows=rows, computed=("size",))
    found = executor.process_qgis_expression(expression)
    assert found == ((expression, False) if kept else (None, None))


@pytest.mark.parametrize("provider", ["memory", "delimitedtext"])
def test_a_subset_that_is_a_qgis_expression_keeps_it(provider):
    executor = _executor(provider, "Point?crs=EPSG:2154", "memory", ["nom"])
    assert executor.process_qgis_expression('$id IN (4, 9)') == ('$id IN (4, 9)', False)


def test_a_list_too_long_for_a_file_is_refused():
    """2026-12-28: an expression the file does not read is listed too: 5,001 keys froze QGIS or were refused by GDAL."""
    executor = _file("ESRI Shapefile", ["nom"])
    assert build(executor, [_Feature(number) for number in range(5000)], is_numeric=True)
    assert build(executor, [_Feature(number) for number in range(5001)], is_numeric=True) is None
    assert "5,001" in executor.last_refusal and "GeoPackage" in executor.last_refusal


def test_memory_layer_without_key_uses_dollar_id():
    executor = _executor("memory", "Point?crs=EPSG:2154", "memory", ["nom"])
    assert build(executor, [_Feature(1), _Feature(2)], is_numeric=True) == "$id IN (1, 2)"


@pytest.mark.parametrize("provider, source, text", [
    ("WFS", WFS_URI, "web service"),
    ("virtual", "?query=SELECT * FROM t", "virtual layer"),
])
def test_feature_ids_are_refused_where_they_cannot_be_listed(provider, source, text):
    executor = _executor(provider, source, "ogr", ["nom", "population"])
    assert build(executor, [_Feature(1)], is_numeric=True) is None
    assert text in executor.last_refusal


@pytest.mark.parametrize("count, refused", [(500, False), (501, True)])
def test_web_service_key_list_is_bounded(count, refused):
    executor = _executor("WFS", WFS_URI, "ogr", ["cleabs", "population"], "cleabs")
    features = [_Feature(i, {"cleabs": f"COMMUNE_{i}"}) for i in range(count)]
    expression = build(executor, features, is_numeric=False)
    assert (expression is None) is refused
    assert bool(executor.last_refusal) is refused


def test_oracle_lists_are_split_by_1000():
    executor = _executor("oracle", "dbname='x' table=\"A\".\"T\"", "ogr", ["ID"], "ID")
    expression = build(executor, [_Feature(i, {"ID": i}) for i in range(2001)], is_numeric=True)
    assert expression.count('"ID" IN (') == 3 and expression.startswith('("ID" IN (0, 1')


def test_real_key_field_keeps_its_values_and_null_qvariants():
    executor = _executor("ogr", "/data/communes.shp", "ogr", ["nom", "insee"], primary_key="insee")
    features = [_Feature(1, {"insee": "01001"}), _Feature(2, {"insee": "L'Isle"}), _Feature(3, {"insee": _Null()})]
    assert build(executor, features, is_numeric=False) == "\"insee\" IN ('01001', 'L''Isle', NULL)"


def test_memory_text_key_is_a_qgis_expression_literal():
    executor = _executor("memory", "Point?crs=EPSG:2154", "memory", ["nom"], primary_key="nom")
    expression = build(executor, [_Feature(1, {"nom": "b\\c"})], is_numeric=False)
    assert expression == '"nom" IN (' + "'b" + "\\" * 2 + "c')"


@pytest.mark.parametrize("provider", ["memory", "delimitedtext", "virtual", "ogr"])
@pytest.mark.parametrize("field, listed", [("computed", True), ("nom", False)])
def test_a_subset_that_cannot_read_a_virtual_field_has_its_features_listed(provider, field, listed):
    """2026-12-28: a layer in memory reads its subset on its own fields: a virtual or joined one emptied it."""
    executor = _executor(provider, "/data/communes", "ogr", ["nom", "computed"])
    fields = _Fields(["nom", "computed"], computed=("computed",))
    executor.layer.fields = lambda: fields

    written, _is_field = executor.process_qgis_expression(f'"{field}" = 1')

    assert (written is None) is listed
