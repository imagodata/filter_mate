# -*- coding: utf-8 -*-
"""The one reading of a choice of source features (adapters/native_filter/choice.py).

EXPLORING read its widgets into features and a selection expression; a panel reads a choice it keeps (mode,
expression, keys) the same way (design of the composite panels, section 9). The expressions must stay
byte-identical to those EXPLORING built: they are stored in the history and the favorites.
"""
import importlib.util
import pathlib
import sys
from types import ModuleType, SimpleNamespace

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


# --- thousands of keys (2026-12-27): 100 000 features in memory or in a Shapefile were compared with each of them -----

class _Asked(_Request):
    """A request that keeps what it asks for."""
    Flag = SimpleNamespace(NoGeometry="no geometry")

    def __init__(self):
        super().__init__()
        self.ids = self.fields = self.limit = None
        self.geometry = True

    def setFilterFids(self, ids):
        self.ids = set(ids)
        return self

    def setFlags(self, _flags):
        self.geometry = False
        return self

    def setSubsetOfAttributes(self, indexes):
        self.fields = indexes
        return self

    def setNoAttributes(self):
        return self.setSubsetOfAttributes([])

    def setLimit(self, limit):
        self.limit = limit
        return self


class _Keyed:
    """Features 10, 11, 12… of the keys given, in memory; ``asked``: the requests, ``read``: how many features each went
    through."""

    def __init__(self, keys, numeric=True, provider="memory", storage="Memory storage"):
        self.features = [SimpleNamespace(id=lambda fid=fid: fid, attribute=lambda _index, key=key: key)
                         for fid, key in enumerate(keys, 10)]
        self.numeric, self.asked, self.read = numeric, [], []
        self.providerType = lambda: provider
        self.dataProvider = lambda: SimpleNamespace(storageType=lambda: storage)

    def fields(self):
        return SimpleNamespace(indexOf=lambda name: 0 if name == "code" else -1,
                               at=lambda _index: SimpleNamespace(isNumeric=lambda: self.numeric))

    def getFeatures(self, request):
        self.asked.append(request)
        self.read.append(0)
        shown = [feature for feature in self.features if request.ids is None or feature.id() in request.ids]
        for feature in shown[:request.limit]:
            self.read[-1] += 1
            yield feature

    def materialize(self, request):
        """The same in a layer in memory, that Python goes through none of."""
        found = len(list(self.getFeatures(request)))
        self.read[-1] = 0
        return SimpleNamespace(featureCount=lambda: found)


_PKG = "fm_native_filter_long_choice_test"


@pytest.fixture
def long_choice(monkeypatch):
    """The module in its package: which layers QGIS compares one by one is a rule of the OGR backend."""
    if _PKG not in sys.modules:
        for name in ("", ".core", ".adapters", ".adapters.backends", ".adapters.backends.ogr",
                     ".adapters.native_filter", ".infrastructure", ".infrastructure.database"):
            package = ModuleType(_PKG + name)
            package.__path__ = [str(_ROOT.joinpath(*name.split(".")))]
            sys.modules[_PKG + name] = package
    module = importlib.import_module(_PKG + ".adapters.native_filter.choice")
    monkeypatch.setattr(module, "QgsFeatureRequest", _Asked)
    monkeypatch.setattr(module, "_with_layer_context", lambda request, layer: request)
    monkeypatch.setattr(module, "_is_web_service", lambda layer: False)
    return module


INFOS = {"primary_key_name": "code", "primary_key_is_numeric": True}


def test_a_long_choice_is_looked_up_where_qgis_compares_each_key(long_choice):
    choice, layer, keys = long_choice, _Keyed(range(1000)), list(range(0, 1000, 2))
    reading = choice.read_choice(layer, INFOS, "multiple_selection", "", keys)
    assert [feature.attribute(0) for feature in reading.features] == keys
    assert reading.expression == choice.key_expression("code", keys, True), "what is stored and sent does not change"
    assert [(request.expression, request.ids) for request in layer.asked] == [(None, None)]
    assert choice.ids_shown(layer, INFOS, keys) == [10 + key for key in keys] and layer.asked[1].fields == [0]


@pytest.mark.parametrize("storage", ["KML", "GML", "GPX", "AutoCAD DXF", "GeoJSONSeq", "Memory storage"])
def test_a_long_choice_is_read_in_the_pass_that_finds_it(long_choice, storage):
    """2026-12-28: found, then asked for by their ids. OGR reads such a file from the start for each of them: 12 s for
    3 000 features of a KML. And QGIS gives those of a layer in memory in no order."""
    choice, keys = long_choice, list(range(0, 3000, 2))
    for read in (lambda layer: choice.read_choice(layer, INFOS, "multiple_selection", "", keys).features,
                 lambda layer: choice.features_matching(layer, "", "code", keys),
                 lambda layer: choice.ids_shown(layer, INFOS, keys),
                 lambda layer: list(choice.features_of_keys(layer, None, [10 + key for key in keys]))):
        layer = _Keyed(range(3000), provider="memory" if storage == "Memory storage" else "ogr", storage=storage)
        found = [feature if isinstance(feature, int) else feature.id() for feature in read(layer)]
        assert found == [10 + key for key in keys], "in the order of the layer"
        assert layer.read == [3000] and layer.asked[0].ids is None


def test_a_short_choice_and_one_a_database_looks_up_are_asked_as_before(long_choice):
    choice, layer, keys = long_choice, _Keyed(range(500)), list(range(long_choice.MOST_COMPARED + 1))
    choice.read_choice(layer, INFOS, "multiple_selection", "", keys[:-1])
    assert [request.expression for request in layer.asked] == [choice.key_expression("code", keys[:-1], True)]
    for provider, storage in (("ogr", "GPKG"), ("postgres", "PostgreSQL database with PostGIS extension")):
        layer = _Keyed(range(500), provider=provider, storage=storage)
        choice.read_choice(layer, INFOS, "multiple_selection", "", keys)
        assert [request.expression for request in layer.asked] == [choice.key_expression("code", keys, True)]


@pytest.mark.parametrize("provider, storage, one_by_one", [
    ("memory", "Memory storage", True), ("ogr", "ESRI Shapefile", True), ("ogr", "GeoJSON", True),
    ("delimitedtext", "Delimited text file", True), ("ogr", "GPKG", False), ("ogr", "SQLite", False),
    ("postgres", "PostgreSQL database with PostGIS extension", False), ("spatialite", "SQLite", False)])
def test_where_qgis_compares_each_key(long_choice, provider, storage, one_by_one):
    assert long_choice.compares_each(_Keyed([], provider=provider, storage=storage)) is one_by_one


def test_a_key_is_looked_up_as_the_list_compares_it(long_choice):
    choice, null = long_choice, SimpleNamespace(isNull=lambda: True)

    def ids(*asked):
        return [feature.id() for feature in choice.features_of_keys(*asked)]
    numbers = _Keyed([1, 2.0, 7, None, null, 2.5])
    assert ids(numbers, "code", ["1", 2, 7.0, "x", None]) == [10, 11, 12], "a number read as a text"
    texts = _Keyed(["1", "01", "a", "A", None, "2.0"], numeric=False)
    assert ids(texts, "code", ["01", "a", 2, "None"]) == [11, 12], "and a text for what it is"
    assert ids(_Keyed("abcd"), None, [11, "13", 99]) == [11, 13], "without a key: the ids in QGIS"


def test_two_features_let_through_are_enough_to_know(long_choice):
    choice, layer, keys = long_choice, _Keyed(range(1000)), list(range(500))
    assert choice.keys_let_through(layer, INFOS, keys) == (choice.key_expression("code", keys, True), 2)
    assert layer.read == [2], "the layer is not read to its end"


@pytest.mark.parametrize("provider, storage", [("ogr", "GeoJSON"), ("ogr", "GPKG")])
@pytest.mark.parametrize("keys", [[], [1], [1, 2, 3], [7000], list(range(500)), list(range(4990, 5500))], ids=len)
def test_a_task_finds_the_same_features_let_through(long_choice, provider, storage, keys):
    """2026-12-29: two readings of a GeoJSON of 300,000 places for « One » and « Several », 1.3 s on the interface."""
    choice, layer = long_choice, _Keyed(range(5000), provider=provider, storage=storage)
    expression, count = choice.let_through_apart(layer, INFOS, keys)
    assert layer.asked == [], "on the thread of the interface"
    read = _Keyed(range(5000), provider=provider, storage=storage)
    assert (expression, count(read.getFeatures)) == choice.keys_let_through(layer, INFOS, keys)
    assert [request.expression for request in read.asked] == [request.expression for request in layer.asked[-1:]]


@pytest.mark.parametrize("provider, storage", [("ogr", "GeoJSON"), ("ogr", "GPKG"), ("memory", "Memory storage")])
@pytest.mark.parametrize("shown", [0, 7, 20, 21, 2500])
def test_the_few_let_through_are_read_as_they_are_counted(long_choice, provider, storage, shown):
    """2026-12-30: 75,000 ticked, then a filter: counted, then read, 1 s more for a GeoJSON. And those that are too many
    are not read whole to learn it: 0.1 s more for 5,000 in memory."""
    choice, keys = long_choice, list(range(2500))
    layer, again = (_Keyed(range(2500 - shown, 2500), provider=provider, storage=storage) for _turn in range(2))
    expression, found = choice.features_let_through(layer, INFOS, keys, at_most=20)
    assert expression == choice.key_expression("code", keys, True)
    whole = [request for request in layer.asked if request.geometry]
    if shown > 20:
        assert found is None and max(layer.read) <= 21 and len(whole) == (storage == "GeoJSON")
        return
    wanted = choice.features_matching(again, expression, "code", keys)
    assert [feature.id() for feature in found] == [feature.id() for feature in wanted] and len(found) == shown
    assert len(whole) == (1 if shown or storage == "GeoJSON" else 0) and all(request.fields is None for request in whole)
    if storage == "GeoJSON":
        assert len(layer.asked) == 1, "the file is gone through once"
    elif shown:
        assert whole[0].ids == {feature.id() for feature in wanted}
    assert choice.features_let_through(layer, INFOS, [], at_most=20) == (None, [])


def test_the_first_of_many_keys_are_looked_up_before_all_of_them(long_choice, monkeypatch):
    """2026-12-28: 0.2 s for the 75,000 of a click in a chart, whose first ones tell as much."""
    choice, layer, keys = long_choice, _Keyed(range(5000), provider="ogr", storage="GPKG"), list(range(3000))
    first, whole = (choice.key_expression("code", some, True) for some in (keys[:choice.FIRST_KEYS + 2], keys))
    assert choice.keys_let_through(layer, INFOS, keys) == (whole, 2)
    assert [request.expression for request in layer.asked] == [first]
    assert layer.read == [0], "each feature given to Python lets the tasks go first"
    layer = _Keyed([], provider="ogr", storage="GPKG")
    assert choice.keys_let_through(layer, INFOS, keys) == (whole, 0), "its filter may hide the first ones"
    assert [request.expression for request in layer.asked] == [first, whole]
    for some, at_most in ((keys[:1000], 2), (keys, len(keys))):
        layer = _Keyed(range(5000), provider="ogr", storage="GPKG")
        assert choice.keys_let_through(layer, INFOS, some, at_most=at_most) == (
            choice.key_expression("code", some, True), at_most) and len(layer.asked) == 1
    layer = _Keyed(range(5000))
    assert choice.keys_let_through(layer, INFOS, keys) == (whole, 2) and len(layer.asked) == 1, "read in one pass"
    layer, keys = _Keyed(range(5000), provider="ogr", storage="GPKG"), [None] * 2000 + keys
    assert choice.keys_let_through(layer, INFOS, keys) == (choice.key_expression("code", keys, True), 2)
    assert len(layer.asked) == 1, "the first ones have no value"
