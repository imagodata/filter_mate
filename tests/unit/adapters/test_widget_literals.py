"""A widget's subset literals follow the source's dialect, while feature-request expressions remain QGIS."""
import importlib
from pathlib import Path
import sqlite3
import sys
import types
from unittest.mock import Mock

import pytest

from filtermate_core.filter.pk_formatter import qgis_string_literal, sql_string_literal

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[3]
PKG = "fm_widget_literals_test"
TEXT = ["L'Isle", r"a\b", "a\nb", r"a\nb", "a\tb", "a\\'b", "été", "x') OR 1=1 --"]


@pytest.fixture
def widgets(monkeypatch):
    for suffix in ("", ".adapters", ".adapters.agent", ".core"):
        package = types.ModuleType(PKG + suffix)
        package.__path__ = [str(ROOT.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(ROOT)]
        monkeypatch.setitem(sys.modules, package.__name__, package)
    module = importlib.import_module(PKG + ".adapters.agent.agent_widgets")
    monkeypatch.setattr(module, "quote_value", lambda value: qgis_string_literal(value) if isinstance(value, str) else repr(value))
    return module


def layer(provider):
    return types.SimpleNamespace(providerType=lambda: provider, source=lambda: "")


@pytest.mark.parametrize("provider", ["ogr", "postgres", "spatialite", "virtual"])
@pytest.mark.parametrize("text", TEXT)
def test_sql_subset_literals_round_trip_without_adding_escapes(widgets, provider, text):
    quote = getattr(widgets, "value_quoter", lambda layer: widgets.quote_value)(layer(provider))
    literal = quote(text)
    assert literal == sql_string_literal(text)
    with sqlite3.connect(":memory:") as db:
        assert db.execute("SELECT " + literal).fetchone()[0] == text


@pytest.mark.parametrize("provider", ["memory", "delimitedtext", "WFS", "OAPIF", "sensorthings"])
@pytest.mark.parametrize("text", TEXT)
def test_expression_subset_literals_keep_qgis_escapes(widgets, provider, text):
    quote = getattr(widgets, "value_quoter", lambda layer: widgets.quote_value)(layer(provider))
    assert quote(text) == qgis_string_literal(text)


@pytest.mark.parametrize("provider", ["memory", "ogr", "postgres"])
@pytest.mark.parametrize("value", [None, 42, 0.125, True])
def test_nontext_literals_keep_the_existing_qgis_formatter(widgets, monkeypatch, provider, value):
    fallback = Mock(return_value="literal")
    monkeypatch.setattr(widgets, "quote_value", fallback)
    quote = getattr(widgets, "value_quoter", lambda layer: widgets.quote_value)(layer(provider))
    assert quote(value) == "literal"
    fallback.assert_called_once_with(value)
