"""Selection adapter boundaries: reject bad targets/expressions and never write a subset."""
import importlib
from pathlib import Path
import sys
import types

import pytest

from filtermate_core.filter.pk_formatter import qgis_string_literal

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[3]
PKG = "fm_chart_selection_test"


class Layer:
    def __init__(self, valid=True, provider="memory"):
        self.valid, self.provider = valid, provider
        self.calls = []

    def isValid(self):  # noqa: N802 - QGIS
        return self.valid

    def providerType(self):  # noqa: N802 - QGIS
        return self.provider

    def source(self):
        return ""

    def selectByExpression(self, expression, behavior):  # noqa: N802 - QGIS
        self.calls.append(("select", expression, behavior))

    def removeSelection(self):  # noqa: N802 - QGIS
        self.calls.append(("clear",))


@pytest.fixture
def adapter(monkeypatch):
    for suffix in ("", ".adapters", ".adapters.modules"):
        package = types.ModuleType(PKG + suffix)
        package.__path__ = [str(ROOT.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(ROOT)]
        monkeypatch.setitem(sys.modules, package.__name__, package)

    class Expression:
        def __init__(self, text):
            self.text = text

        def hasParserError(self):  # noqa: N802 - QGIS
            return self.text == '"f" IN ('

        quotedColumnRef = staticmethod(lambda name: '"' + name.replace('"', '""') + '"')
        quotedValue = staticmethod(qgis_string_literal)

    behavior = types.SimpleNamespace(SetSelection=123)
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsExpression", Expression)
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsVectorLayer", types.SimpleNamespace(SelectBehavior=behavior))
    monkeypatch.setattr(sys.modules["qgis.core"], "Qgis", types.SimpleNamespace(SelectBehavior=behavior))
    monkeypatch.delitem(sys.modules, PKG + ".adapters.modules.chart_selection", raising=False)
    return importlib.import_module(PKG + ".adapters.modules.chart_selection")


def test_select_sets_or_clears(adapter):
    layer = Layer()
    assert adapter.select(layer, '"f" = 1')
    assert layer.calls == [("select", '"f" = 1', 123)]
    assert adapter.select(layer, "")
    assert layer.calls[-1] == ("clear",)


def test_a_parser_error_leaves_the_selection_untouched(adapter):
    layer = Layer()
    assert not adapter.select(layer, '"f" IN (') and layer.calls == []


@pytest.mark.parametrize("layer", [None, Layer(valid=False)])
def test_no_valid_layer_is_false(adapter, layer):
    assert not adapter.select(layer, '"f" = 1')


def test_a_deleted_layer_is_safe(adapter):
    class Deleted(Layer):
        def isValid(self):  # noqa: N802 - QGIS
            raise RuntimeError("wrapped object deleted")
    assert not adapter.select(Deleted(), '"f" = 1')


def test_stale_bars_cannot_select_a_web_service(adapter):
    layer = Layer(provider="WFS")
    assert not adapter.select(layer, '"f" = 1') and layer.calls == []


def test_qgis_quoting_is_exposed_even_for_a_sql_sources_selection(adapter):
    assert adapter.quote_value("a\nb") == "'a\\nb'"
    assert adapter.quote_field('a"b') == '"a""b"'
