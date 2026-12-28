# -*- coding: utf-8 -*-
"""The one reading of a choice of source features (adapters/native_filter/choice.py).

EXPLORING read its widgets into features and a selection expression; a panel reads a choice it keeps (mode,
expression, keys) the same way (design of the composite panels, section 9). The expressions must stay
byte-identical to those EXPLORING built: they are stored in the history and the favorites.
"""
import importlib.util
import pathlib
import sys
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_NAME = "fm_native_filter_choice_test"


@pytest.fixture
def choice(monkeypatch):
    if _NAME not in sys.modules:
        spec = importlib.util.spec_from_file_location(_NAME, _ROOT / "adapters" / "native_filter" / "choice.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[_NAME] = module
        spec.loader.exec_module(module)
    module = sys.modules[_NAME]
    monkeypatch.setattr(module, "QgsFeatureRequest", _Request)
    monkeypatch.setattr(module, "_with_layer_context", lambda request, layer: request)
    monkeypatch.setattr(module, "_is_web_service", lambda layer: getattr(layer, "remote", False))
    return module


class _Request:
    def __init__(self):
        self.expression = None

    def setFilterExpression(self, expression):
        self.expression = expression
        return self


class _Layer:
    """A layer whose features are those its ``matches`` keeps for the expression asked."""

    def __init__(self, matches=None, remote=False, fields=("code", "nom")):
        self.asked = []
        self.matches = matches or (lambda expression: [SimpleNamespace(id=lambda: 1)])
        self.remote = remote
        self._fields = fields

    def getFeatures(self, request):
        self.asked.append(request.expression)
        return iter(self.matches(request.expression))

    def fields(self):
        names = self._fields
        return SimpleNamespace(indexOf=lambda name: names.index(name) if name in names else -1)


def test_key_expression_strings(choice):
    key = choice.key_expression
    assert key("code", [1, 2], True) == '"code" IN (1, 2)'
    assert key("code", [7], True, single=True) == '"code" = 7'
    assert key("nom", ["l'Isle"], False) == '"nom" IN (\'l\'\'Isle\')'
    assert key("code", [1, 2, 3], True, in_list_max=2) == '("code" IN (1, 2) OR "code" IN (3))'
    assert key(None, [4, 5], True) == '$id IN (4, 5)'
    assert key(None, [4], True, single=True) == '$id = 4'
    assert key("code", [], True) is None
    assert key('a"b', [1], True) == '"a""b" IN (1)'  # 2026-12-27: the quote ended the name
    assert key('a"b', [1], True, single=True) == '"a""b" = 1'


def test_how_many_keys_a_layer_lets_through_is_read_lightly(choice, monkeypatch):
    asked = []

    class Light(_Request):
        Flag = SimpleNamespace(NoGeometry="no geometry")

        def __getattr__(self, name):
            return lambda *args: asked.append((name, *args))
    monkeypatch.setattr(choice, "QgsFeatureRequest", Light)
    infos = {"primary_key_name": "code", "primary_key_is_numeric": True}
    two = _Layer(lambda _expression: ["a", "b"])
    assert choice.keys_let_through(two, infos, [1, 2, 3]) == ('"code" IN (1, 2, 3)', 2)
    assert asked == [("setFlags", "no geometry"), ("setNoAttributes",), ("setLimit", 2)]
    assert choice.keys_let_through(_Layer(lambda _expression: []), {}, [4]) == ("$id IN (4)", 0)
    assert choice.keys_let_through(_Layer(), infos, []) == (None, 0)


@pytest.mark.parametrize("mode, expression, keys", [
    ("custom_selection", "", ()),
    ("custom_selection", '"nom"', ()),
    ("multiple_selection", "", ()),
    ("single_selection", "", ()),
])
def test_read_choice_empty(choice, mode, expression, keys):
    layer = _Layer()
    reading = choice.read_choice(layer, {"primary_key_name": "code"}, mode, expression, keys)
    assert reading.empty is True
    assert reading.features == []
    assert reading.refusal is None
    assert layer.asked == []


def test_read_choice_refuses_an_expression_that_keeps_nothing(choice):
    reading = choice.read_choice(_Layer(matches=lambda expression: []), {}, "custom_selection", '"pop" > 1e9')
    assert reading.empty is False
    assert reading.refusal == choice.REFUSED_KEEPS_NOTHING
    assert reading.features == []


def test_read_choice_refuses_a_web_service_source(choice):
    reading = choice.read_choice(_Layer(remote=True), {"primary_key_name": "code"}, "multiple_selection", "", [1])
    assert reading.refusal == choice.REFUSED_WEB_SERVICE
    assert reading.features == []


def test_read_choice_refuses_an_unknown_mode(choice):
    with pytest.raises(ValueError):
        choice.read_choice(_Layer(), {}, "all", "", [1])


@pytest.mark.parametrize("infos, fields", [({"primary_key_name": "nom"}, [1]), ({"primary_key_name": "gone"}, []),
                                           ({}, [])])
def test_what_is_selected_on_the_map_is_read_for_its_key_alone(choice, monkeypatch, infos, fields):
    asked = []

    class ById(_Request):
        Flag = SimpleNamespace(NoGeometry="no geometry")

        def setFilterFids(self, ids):
            asked.append(ids)
            return self

        def setFlags(self, flags):
            asked.append(flags)

        def setSubsetOfAttributes(self, indexes):
            asked.append(indexes)
    monkeypatch.setattr(choice, "QgsFeatureRequest", ById)
    assert len(choice.read_for_key(_Layer(), infos, [7, 8])) == 1
    assert asked == [[7, 8], "no geometry", fields]  # the fields last: the flags would forget them


def test_read_choice_keys_read_the_features(choice):
    infos = {"primary_key_name": "code", "primary_key_is_numeric": True}
    layer = _Layer()
    reading = choice.read_choice(layer, infos, "multiple_selection", "", [1, 2])
    assert layer.asked == ['"code" IN (1, 2)']
    assert reading.expression == '"code" IN (1, 2)'
    assert len(reading.features) == 1 and reading.empty is False and reading.refusal is None
    choice.read_choice(layer, infos, "single_selection", "", [1])
    assert layer.asked[-1] == '"code" = 1'


def test_read_choice_key_not_a_field_reads_by_feature_id(choice):
    infos = {"primary_key_name": "fid", "primary_key_is_numeric": True}
    layer = _Layer(fields=("code",))
    choice.read_choice(layer, infos, "multiple_selection", "", [3, 4])
    assert layer.asked == ['$id IN (3, 4)']


def test_read_choice_custom_expression(choice):
    layer = _Layer()
    reading = choice.read_choice(layer, {}, "custom_selection", '"pop" > 5')
    assert layer.asked == ['"pop" > 5']
    assert reading.expression == '"pop" > 5'
