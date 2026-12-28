# -*- coding: utf-8 -*-
"""Filter from thousands of rows ticked in EXPLORING: the filter of the source layer lists them all.

2026-12-28: of 30,000 rows of a GeoPackage, the plain list held QGIS 75 s (GDAL parses it at each read, 1.1 s), while the
targets had one JSON literal since 2026-10-17; the source has it too. A layer QGIS compares with each key, one after the
other, refuses more than its targets do, in words. The expressions of QGIS are faked here; the real ones are in
``tests/qgis_headless/check_native_translation.py`` (``long_key_lists``, ``refused_lists``).
"""
import importlib
import pathlib
import re
import sqlite3
import sys
from types import ModuleType, SimpleNamespace

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_long_key_lists_test"
INTEGER, REAL, TEXT = 4, 6, 10  # QMetaType


class _Literal:
    def __init__(self, text):
        self.read = text[1:-1].replace("''", "'") if text[0] == "'" else None if text == "NULL" \
            else float(text) if "." in text else int(text)

    def value(self):
        return self.read


class _Column:
    def __init__(self, name):
        self.name = lambda: name


class _In:
    def __init__(self, left, items, negated):
        self.node, self.isNotIn = (lambda: left), (lambda: negated)
        self.list = lambda: SimpleNamespace(list=lambda: items)


class _Expression:
    """``"field" IN (…)`` alone is read; any other text is some other node."""

    def __init__(self, text):
        found = re.match(r"""\s*(?:"(\w+)"|\$id) (NOT )?IN \((.*)\)\s*$""", text)
        self.node = _In(_Column(found.group(1)) if found.group(1) else object(),
                        [_Literal(item) for item in found.group(3).split(", ")], bool(found.group(2))) if found else object()

    def hasParserError(self):
        return False

    def rootNode(self):
        return self.node


class _Layer:
    def __init__(self, provider="ogr", storage="GPKG", rows=30000, subset=""):
        self.providerType, self.name, self.featureCount = (lambda: provider), (lambda: "trees"), (lambda: rows)
        self.subsetString = lambda: subset
        fields = [SimpleNamespace(name=lambda name=name: name, type=lambda kind=kind: kind, typeName=lambda: "")
                  for name, kind in (("fid", INTEGER), ("height", REAL), ("code", TEXT))]
        self.dataProvider = lambda: SimpleNamespace(storageType=lambda: storage, fields=lambda: fields)


@pytest.fixture
def modules(monkeypatch):
    """(native_filter_translation, attribute_filter_executor), in their package."""
    if _PKG not in sys.modules:
        for name in ("", ".core", ".core.filter", ".core.tasks", ".core.tasks.executors", ".adapters", ".adapters.qgis",
                     ".adapters.backends", ".adapters.backends.ogr", ".infrastructure", ".infrastructure.database"):
            package = ModuleType(_PKG + name)
            package.__path__ = [str(_ROOT.joinpath(*name.split(".")))]
            sys.modules[_PKG + name] = package
        utils = ModuleType(_PKG + ".infrastructure.utils")
        utils.safe_set_subset_string = None
        sys.modules[utils.__name__] = utils
    core = sys.modules["qgis.core"]
    for name, stand_in in (("QgsExpression", _Expression), ("QgsExpressionNodeInOperator", _In),
                           ("QgsExpressionNodeColumnRef", _Column), ("QgsExpressionNodeLiteral", _Literal)):
        monkeypatch.setattr(core, name, stand_in, raising=False)
    translation = importlib.import_module(_PKG + ".adapters.qgis.native_filter_translation")
    executor = importlib.import_module(_PKG + ".core.tasks.executors.attribute_filter_executor")
    builder = importlib.import_module(_PKG + ".adapters.backends.ogr.expression_builder")
    monkeypatch.setattr(builder, "json1_available", lambda: True)
    monkeypatch.setattr(translation, "_survives_sanitizer", lambda _layer, _sql: True)
    monkeypatch.setattr(executor, "translate", lambda _context, text: text)
    return SimpleNamespace(translation=translation, executor=executor, builder=builder)


def listed(field, keys):
    return f'"{field}" IN ({", ".join(map(str, keys))})'


@pytest.mark.parametrize("field, keys", [
    ("fid", list(range(1, 3000, 2))), ("code", ["a%d" % number if number % 7 else "l''arbre %d" % number
                                                for number in range(1, 3000, 2)])])
def test_a_long_list_of_the_source_is_one_literal_that_keeps_the_same_rows(modules, field, keys):
    plain = listed(field, keys if field == "fid" else [f"'{key}'" for key in keys])
    subset = modules.translation.subset_for_layer(_Layer(), " " + plain)
    assert subset.count("json_each(") == 1 and subset.startswith(f'"{field}"')
    database = sqlite3.connect(":memory:")
    database.execute('CREATE TABLE trees ("fid" INTEGER PRIMARY KEY, "code" TEXT COLLATE NOCASE)')
    database.executemany("INSERT INTO trees VALUES (?, ?)", [
        (number, None if number % 11 == 0 else "l'arbre %d" % number if number % 7 == 0 else "a%d" % number)
        for number in range(1, 4000)])
    for shape in ("{}", "NOT ({})", '("fid" < 99) AND ({})', '("fid" < 99) OR ({})'):
        kept = [database.execute(f"SELECT fid FROM trees WHERE {shape.format(text)}").fetchall()  # nosec B608
                for text in (plain, subset)]
        assert kept[0] == kept[1] and kept[0], shape


@pytest.mark.parametrize("layer, expression", [
    (_Layer(), listed("fid", range(1000))),  # as short as before
    (_Layer(), listed("fid", range(1500)).replace(" IN", " NOT IN")),
    (_Layer(), listed("fid", range(1500)) + ' AND "height" > 2'),
    (_Layer(), listed("fid", ["NULL", *range(1500)])),  # NULL among the keys: nothing under a NOT
    (_Layer(), listed("fid", [f"'{number}'" for number in range(1500)])),  # texts for a field of numbers
    (_Layer(), listed("height", [number + .5 for number in range(1500)])),  # QGIS compares them with a tolerance
    (_Layer(), listed("other", range(1500))),
    (_Layer(storage="ESRI Shapefile"), listed("fid", range(1500))),
    (_Layer(provider="postgres", storage="PostgreSQL"), listed("fid", range(1500)))])
def test_any_other_expression_is_written_as_before(modules, layer, expression):
    assert modules.translation._long_list_subset(layer, expression) is None


def test_the_list_stays_plain_where_sqlite_reads_no_json(modules, monkeypatch):
    monkeypatch.setattr(modules.builder, "json1_available", lambda: False)
    assert modules.translation._long_list_subset(_Layer(), listed("fid", range(1500))) is None


@pytest.mark.parametrize("provider, storage, rows, count, most", [
    ("ogr", "ESRI Shapefile", 30000, 5001, "5,000"), ("ogr", "GeoJSON", 6000, 5001, "5,000"),
    ("memory", "Memory storage", 30000, 5001, "5,000"), ("memory", "Memory storage", 16000, 6251, "6,250"),
    ("delimitedtext", "Delimited text file", 30000, 5001, "5,000"),
    ("ogr", "ESRI Shapefile", 30000, 5000, None), ("memory", "Memory storage", 30000, 5000, None),
    ("memory", "Memory storage", 10000, 9999, None), ("memory", "Memory storage", 16000, 6250, None),
    ("ogr", "GPKG", 30000, 29999, None), ("postgres", "PostgreSQL", 30000, 29999, None)])
def test_too_many_keys_for_a_layer_qgis_compares_with_each_are_refused_in_words(modules, provider, storage, rows, count,
                                                                                most):
    layer = _Layer(provider, storage, rows)
    executor = SimpleNamespace(layer=layer)
    said = modules.executor.AttributeFilterExecutor._compared_list_refusal(executor, listed("fid", range(count)))
    assert (said is None) if most is None else said.startswith(f"trees: {count:,} selected features, more than the {most} ")
    by_id = listed("fid", range(count)).replace('"fid"', "$id")  # a layer without a key: its ids in QGIS
    assert bool(modules.executor.AttributeFilterExecutor._compared_list_refusal(executor, by_id)) is bool(most)


@pytest.mark.parametrize("whole, most", [(100000, "5,000"), (10000, None)])
def test_the_rows_the_filter_of_now_hides_are_compared_too(modules, monkeypatch, whole, most):
    """« Replace » reads them all: 8,000 keys were listed for the 100,000 rows behind the 8,000 shown, 8e8 comparisons a
    read."""
    refusal = importlib.import_module(_PKG + ".adapters.backends.source_refusal")
    monkeypatch.setattr(refusal, "unfiltered_copy", lambda _layer: _Layer("memory", "Memory storage", whole))
    executor = SimpleNamespace(layer=_Layer("memory", "Memory storage", 8000, subset='"height" > 2'))
    said = modules.executor.AttributeFilterExecutor._compared_list_refusal(executor, listed("fid", range(8000)))
    assert (said is None) if most is None else f"8,000 selected features, more than the {most} " in said


def test_a_list_of_texts_is_known_for_a_key_list_as_the_plain_one_is(modules):
    """``"code" COLLATE BINARY IN (…)``, as the source is written past 1,000 keys: the next step under AND kept the old
    list beside the new one."""
    plain = listed("code", [f"'a{number}'" for number in range(1500)])
    subset = modules.translation.subset_for_layer(_Layer(), " " + plain)
    orchestrator = importlib.import_module(_PKG + ".core.filter.filter_orchestrator")
    assert "COLLATE BINARY IN" in subset
    for text in (plain, subset, f"NOT ({subset})"):
        for shape in (orchestrator._KEY_LIST_SUBSET_RE, modules.builder._KEY_LIST_START_RE):
            assert shape.match(text).group("name") == "code", shape.pattern
    assert modules.builder._KEY_LIST_START_RE.match('"code" COLLATE BINARY = 3') is None


def test_the_refusal_stops_the_filter_before_the_same_keys_are_listed_again(modules, monkeypatch):
    monkeypatch.setattr(_Expression, "isField", lambda self: False, raising=False)
    monkeypatch.setattr(_Expression, "isValid", lambda self: True, raising=False)
    layer = _Layer("memory", "Memory storage")
    layer.fields = lambda: []
    executor = modules.executor.AttributeFilterExecutor(layer, "ogr", "fid")
    with pytest.raises(ValueError, match="trees: 6,000 selected features"):
        executor.process_qgis_expression(listed("fid", range(6000)))
