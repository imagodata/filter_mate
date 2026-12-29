# -*- coding: utf-8 -*-
"""
2026-12-28: the worker of a task never reads a memory layer of the project, nor its provider.

The main thread writes in the features of a memory layer as its edits are saved, and the worker read them in the same
place in all the cases below: no copy was taken when the task was created, the layer is being edited, has a joined or a
calculated field, a selection, a spatial index, or QGIS looks into it for an expression.

The layers here note each call, to them and to their provider, and the thread that makes it. The code is the real one
(layer_facts, layer_reading, source_refusal, main_thread_reads), in a package of its own; the main thread serves the
worker as the event loop of QGIS does. The real layers are in ``tests/qgis_headless/check_worker_memory_layers.py``.
"""
import ast
import importlib
import queue
import re
import sys
import threading
import types
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[4]
_PKG = "fmtest_worker_reads_pkg"
JOIN, EXPRESSION, PROVIDER = "join", "expression", "provider"


def on_main():
    return threading.current_thread() is threading.main_thread()


class Noted:
    """Answers ``answers`` under the names of the accessors, and notes who asks."""

    def __init__(self, label, calls, answers):
        self.label, self.calls, self.answers = label, calls, answers

    def note(self, what):
        self.calls.append((self.label, what, on_main()))

    def __getattr__(self, name):
        if name.startswith("_") or name not in self.answers:
            raise AttributeError(name)

        def answer(*args):
            self.note(name)
            value = self.answers[name]
            return value(*args) if callable(value) else value
        return answer


class Field:
    def __init__(self, name, origin):
        self._name, self.origin = name, origin

    def name(self):
        return self._name

    def editorWidgetSetup(self):  # noqa: N802 - QGIS name
        return types.SimpleNamespace(type=lambda: "TextEdit")


class Fields(list):
    count = list.__len__
    at = list.__getitem__

    def names(self):
        return [field.name() for field in self]

    def lookupField(self, name):  # noqa: N802 - QGIS name
        return self.names().index(name) if name in self.names() else -1

    indexOf = lookupField  # noqa: N815 - QGIS name


class Feature:
    def __init__(self, fid, **values):
        self._id, self.values = fid, values

    def id(self):
        return self._id

    def __getitem__(self, name):
        return self.values[name]


class Layer(Noted):
    """A layer of the project: ``hidden`` are the ids its subset hides, ``unsaved`` what its edits add. The query of a
    virtual layer, or the subset, reads the layer named ``looks_into``."""

    def __init__(self, project, layer_id, provider="memory", pop=(10, 20, 30), hidden=(), unsaved=(), selected=(),
                 calculated=None, joined=None, indexed=False, looks_into=None):
        self.stored = [Feature(number, id=number, pop=value) for number, value in enumerate(pop, start=1)]
        self.unsaved = [Feature(number, id=None, pop=40) for number in unsaved]
        self.hidden, self.selected = set(hidden), set(selected)
        self.calculated, self.joined, self.looks_into = calculated or {}, joined, looks_into
        fields = Fields([Field("id", PROVIDER), Field("pop", PROVIDER)])
        fields += [Field("of_the_join", JOIN)] if joined is not None else []
        fields += [Field(name, EXPRESSION) for name in self.calculated]
        subset = '"id" NOT IN ({})'.format(", ".join(map(str, sorted(hidden)))) if hidden else ""
        if looks_into and provider == "memory":
            subset, self.hidden = f"\"pop\" > aggregate('{looks_into}')", {0}  # no feature has this id
        self.data = Noted(f"provider of {layer_id}", project.calls, {
            "dataSourceUri": "Point?crs=EPSG:2154", "storageType": "Memory storage", "hasSpatialIndex": 2 if indexed else 1,
            "fields": Fields(fields[:2]), "blockSignals": False, "setSubsetString": self._show,
            "handlePostCloneOperations": lambda _source: None, "featureSource": lambda: Source(self), "featureCount": len(pop)})
        super().__init__(layer_id, project.calls, {
            "id": layer_id, "name": layer_id, "providerType": provider, "source": f"Point?crs=EPSG:2154&uid={layer_id}",
            "isValid": True, "crs": "EPSG:2154", "isSpatial": True, "geometryType": 0, "wkbType": 1, "isEditable": bool(unsaved),
            "displayExpression": "", "fields": fields, "primaryKeyAttributes": [], "dataProvider": self.data,
            "subsetString": lambda: subset if self.hidden else "", "hasSpatialIndex": 2 if indexed else 1,
            "vectorJoins": [Noted("join", project.calls, {"joinLayerId": joined.answers["id"], "joinLayer": joined})]
            if joined is not None else [],
            "expressionField": lambda index: self.calculated.get(fields[index].name(), ""),
            "featureCount": lambda: len(self.shown()), "selectedFeatureCount": len(self.selected),
            "selectedFeatureIds": sorted(self.selected), "getFeatures": self._features,
            "selectedFeatures": lambda: [feature for feature in self.shown() if feature.id() in self.selected],
            "exportNamedStyle": lambda document: document.append("the style"), "metadata": "the metadata",
            "isModified": bool(unsaved)})
        project.layers.append(self)

    def thread(self):
        return "main thread"

    def _show(self, subset):
        self.hidden = set(map(int, re.findall(r"\d+", subset)))

    def _features(self, request=None):
        return iter(Source(self).getFeatures(request))

    def shown(self):
        return [feature for feature in self.stored + self.unsaved if feature.id() not in self.hidden]


class Project:
    def __init__(self):
        self.calls, self.layers = [], []

    def mapLayers(self):  # noqa: N802 - QGIS name
        return {layer.answers["id"]: layer for layer in self.layers}

    def mapLayer(self, layer_id):  # noqa: N802 - QGIS name
        return self.mapLayers().get(layer_id)

    def mapLayersByName(self, name):  # noqa: N802 - QGIS name
        return [layer for layer in self.layers if layer.name() == name]

    def named(self, name):
        return next(layer for layer in self.layers if layer.answers["name"] == name)

    def calls_of_the_worker(self):
        return [call for call in self.calls if not call[2]]


PROJECT = Project()


class Source:
    """QgsVectorLayerFeatureSource: what the layer and those joined to it show as it is made, read anywhere."""

    ids = None

    def __init__(self, layer):
        layer.note("a source of features")
        self.features, self.calculated, self.looks_into = layer.shown(), layer.calculated, layer.looks_into
        self.joined = Source(layer.joined) if layer.joined is not None else None
        self.evaluated = False

    def getFeatures(self, request=None):  # noqa: N802 - QGIS name
        if self.looks_into:
            PROJECT.named(self.looks_into).note("read by QGIS for a query or a subset")
        wanted = request.columns if request is not None else None
        calculated = {name: Expression(text) for name, text in self.calculated.items() if wanted is None or name in wanted}
        if calculated:
            assert not self.evaluated, "QGIS 4.4 crashes: two readings of calculated fields from one source"
            self.evaluated = True
        for feature in self.features:
            if self.ids is not None and feature.id() not in self.ids:
                continue
            read = Feature(feature.id(), **feature.values)
            for name, expression in calculated.items():
                read.values[name] = expression.evaluate(Context(feature=read))
            if self.joined is not None and (wanted is None or "of_the_join" in wanted):
                read.values["of_the_join"] = next((other["pop"] for other in self.joined.getFeatures()
                                                   if other.id() == feature.id()), None)
            if request is None or request.expression is None or request.expression.evaluate(Context(feature=read)):
                yield read


class SelectedSource(Source):
    def __init__(self, layer):
        super().__init__(layer)
        self.ids = set(layer.selected)


class Expression:
    """``"field" > 1`` or ``"field" > total('layer')``: QGIS reads that layer in the thread that evaluates."""

    def __init__(self, text):
        self.text = text.text if isinstance(text, Expression) else text

    def expression(self):
        return self.text

    dump = expression

    def hasParserError(self):  # noqa: N802 - QGIS name
        return False

    def hasEvalError(self):  # noqa: N802 - QGIS name
        return False

    def prepare(self, _context):
        return True

    def referencedFunctions(self):  # noqa: N802 - QGIS name
        return re.findall(r"(\w+)\(", self.text)

    def referencedColumns(self):  # noqa: N802 - QGIS name
        return re.findall(r'"(\w+)"', self.text)

    @staticmethod
    def quotedString(text):  # noqa: N802 - QGIS name
        return f"'{text}'"

    def evaluate(self, context):
        field, limit = re.fullmatch(r'"(\w+)" > (.+)', self.text).groups()
        looked_into = re.search(r"aggregate\('(\w+)'", limit)
        if looked_into:
            layer = PROJECT.named(looked_into.group(1))
            layer.note("read by QGIS for an expression")
            limit = min(feature["pop"] for feature in layer.shown())
        return context.feature[field] > int(limit)


class Context:
    def __init__(self, _other=None, feature=None):
        self.feature = feature

    def setFeature(self, feature):  # noqa: N802 - QGIS name
        self.feature = feature

    def variable(self, _name):
        return None


class Request:
    Flag = types.SimpleNamespace(NoFlags=0, NoGeometry=1, SubsetOfAttributes=2, ExactIntersect=4)

    def __init__(self, other=None):
        self.columns = other.columns if isinstance(other, Request) else None
        self.expression = other.expression if isinstance(other, Request) else other
        self._limit = -1

    def flags(self):
        return 0 if self.columns is None else 2

    def setFlags(self, flags):  # noqa: N802 - QGIS name
        if not flags & 2:
            self.columns = None
        return self

    def setNoAttributes(self):  # noqa: N802 - QGIS name
        self.columns = ()
        return self

    def setSubsetOfAttributes(self, names, _fields):  # noqa: N802 - QGIS name
        self.columns = names

    def subsetOfAttributes(self):  # noqa: N802 - QGIS name
        return []

    def orderBy(self):  # noqa: N802 - QGIS name
        return types.SimpleNamespace(usedAttributes=list)

    def filterExpression(self):  # noqa: N802 - QGIS name
        return self.expression

    def disableFilter(self):  # noqa: N802 - QGIS name
        self.expression = None

    def limit(self):
        return self._limit

    def setLimit(self, limit):  # noqa: N802 - QGIS name
        self._limit = limit

    def expressionContext(self):  # noqa: N802 - QGIS name
        return Context()

    def setFeedback(self, _feedback):  # noqa: N802 - QGIS name
        pass

    setTimeout = setExpressionContext = setFeedback  # noqa: N815 - QGIS names

    def setFilterExpression(self, text):  # noqa: N802 - QGIS name
        self.expression = Expression(text)
        return self


class NewLayer:
    """``QgsVectorLayer(...)``: a layer that lives in the thread that makes it."""

    LayerOptions = types.SimpleNamespace

    def __init__(self, source, name, provider, *_options):
        self.made = (source, name, provider)
        self.on_main, self.features, self.style, self._metadata, self._crs = on_main(), [], None, None, None
        self._fields, self.not_saved = Fields(), None

    def dataProvider(self):  # noqa: N802 - QGIS name
        return types.SimpleNamespace(
            fields=lambda: self._fields, addAttributes=self._fields.extend, addFeatures=self._saved,
            featureCount=lambda: len(self.features), lastError=lambda: "String of length 8 exceeds maximum field length (4)",
            handlePostCloneOperations=self._handed_over)

    def _saved(self, features):  # those before the first value its field refuses, as the memory provider does
        refused = [index for index, feature in enumerate(features) if feature["pop"] == "too long"]
        self.features.extend(features[:refused[0]] if refused else features)
        return not refused, features

    def startEditing(self):  # noqa: N802 - QGIS name
        self.not_saved = []

    def addFeatures(self, features):  # noqa: N802 - QGIS name
        self.not_saved.extend(features)

    def _handed_over(self, provider):  # by the provider of the project, which is asked for its features
        provider.note("asked for its features")

    def crs(self):
        return self._crs

    def setCrs(self, crs):  # noqa: N802 - QGIS name
        self._crs = crs

    def subsetString(self):  # noqa: N802 - QGIS name
        return ""

    def isValid(self):  # noqa: N802 - QGIS name
        return True

    def updateFields(self):  # noqa: N802 - QGIS name
        pass

    updateExtents = updateFields

    def importNamedStyle(self, document):  # noqa: N802 - QGIS name
        self.style = document

    def setMetadata(self, metadata):  # noqa: N802 - QGIS name
        self._metadata = metadata


class Task:
    """QgsTask."""

    Flag = types.SimpleNamespace(CanCancel=1)
    canceled = False

    def __init__(self, *_arguments):
        pass

    def isCanceled(self):  # noqa: N802 - QGIS name
        return self.canceled

    def setProgress(self, _progress):  # noqa: N802 - QGIS name
        pass

    setDependentLayers = setProgress  # noqa: N815 - QGIS name


def _module(name, **content):
    module = types.ModuleType(name)
    module.__dict__.update(content)
    return module


@pytest.fixture
def plugin(monkeypatch):
    """The real modules, on these fakes of QGIS, and an empty project."""
    PROJECT.calls.clear()
    PROJECT.layers.clear()
    core = _module(
        "qgis.core", QgsProject=types.SimpleNamespace(instance=lambda: PROJECT), QgsVectorLayer=NewLayer,
        QgsVectorLayerFeatureSource=Source, QgsVectorLayerSelectedFeatureSource=SelectedSource, QgsExpression=Expression,
        QgsExpressionContext=Context, QgsFeatureRequest=Request, QgsTask=Task, QgsFeedback=object, QgsApplication=None, QgsFeature=Feature,
        QgsWkbTypes=types.SimpleNamespace(displayString=lambda _wkb: "Point"), QgsField=Field,
        QgsExpressionContextUtils=types.SimpleNamespace(globalProjectLayerScopes=lambda layer: layer.id()))
    qtcore = _module("qgis.PyQt.QtCore", QThread=types.SimpleNamespace(
        currentThread=lambda: "main thread" if on_main() else "worker"), QVariant=types.SimpleNamespace(String=10),
        QCoreApplication=types.SimpleNamespace(translate=lambda _context, text: text), QObject=object,
        pyqtSignal=lambda *_types: types.SimpleNamespace(emit=lambda *_values: None))
    for module in (core, qtcore, _module("qgis.PyQt.QtXml", QDomDocument=lambda _name: [])):
        monkeypatch.setitem(sys.modules, module.__name__, module)
    for path in ("", "infrastructure", "infrastructure/utils", "adapters", "adapters/backends", "adapters/qgis", "core",
                 "core/services", "core/export", "core/tasks"):
        package = _module(".".join([_PKG] + path.split("/")) if path else _PKG)
        package.__path__ = [str(ROOT / path)]
        monkeypatch.setitem(sys.modules, package.__name__, package)
    monkeypatch.setitem(sys.modules, f"{_PKG}.infrastructure.utils.validation_utils", _module(
        "validation_utils", is_sip_deleted=lambda _layer: False))
    names = {"domain": "filtermate_core.domain.layer_facts", "main_thread": "filtermate_api.accessors.main_thread",
             "reading": "infrastructure.utils.layer_reading", "facts": "infrastructure.utils.layer_facts",
             "refusal": "adapters.backends.source_refusal"}
    yield types.SimpleNamespace(**{key: importlib.import_module(f"{_PKG}.{name}") for key, name in names.items()})
    for name in [name for name in sys.modules if name.startswith(_PKG)]:
        sys.modules.pop(name)


def in_worker(plugin, function, served=True):
    """``function()`` in a worker, while the main thread takes what it is asked (``served``) as its event loop does."""
    outcome, asked = {}, queue.Queue()

    def run_on_main_thread(call, *args, timeout):
        return plugin.main_thread._dispatch(asked.put, call, args, {}, timeout if served else 0.01)

    def run():
        try:
            outcome["result"] = function()
        except BaseException as error:  # noqa: B902 - handed back to the test
            outcome["error"] = error

    plugin.main_thread.run_on_main_thread = run_on_main_thread
    thread = threading.Thread(target=run)
    thread.start()
    while thread.is_alive():
        try:
            call = asked.get(timeout=0.01)
        except queue.Empty:
            continue
        if served:
            call()
    thread.join()
    if "error" in outcome:
        raise outcome["error"]
    return outcome["result"]


def _ids(features):
    return [feature.id() for feature in features]


CASES = {
    "a plain one": ({}, [1, 2, 3], [1, 2, 3]),
    "filtered": ({"hidden": [2]}, [1, 3], [1, 2, 3]),
    "being edited": ({"unsaved": [-1]}, [1, 2, 3, -1], [1, 2, 3, -1]),  # B1
    "with a calculated field": ({"calculated": {"big": '"pop" > 15'}}, [1, 2, 3], [1, 2, 3]),  # B2
    "with a calculated field, filtered": ({"calculated": {"big": '"pop" > 15'}, "hidden": [2]}, [1, 3], [1, 2, 3]),
    "with a selection": ({"selected": [1, 3]}, [1, 2, 3], [1, 2, 3]),  # B3
    "with a spatial index": ({"indexed": True}, [1, 2, 3], [1, 2, 3]),  # B5
    "with a spatial index, filtered": ({"indexed": True, "hidden": [1]}, [2, 3], [1, 2, 3]),
}


@pytest.mark.parametrize("case", CASES)
def test_all_the_worker_reads_of_a_memory_layer_was_taken_when_the_task_was_created(plugin, case):
    arguments, shown, stored = CASES[case]
    shops = Layer(PROJECT, "shops", **arguments)
    task = plugin.facts.capture_layer_facts(read=["shops"])
    assert not {"getFeatures", "selectedFeatures", "selectedFeatureIds"} & {what for _label, what, _main in PROJECT.calls}
    PROJECT.calls.clear()

    def work():
        with task.read_first():
            read, whole = plugin.refusal.own_reading(shops), plugin.refusal.memory_copy(shops)
            found = _ids(read.getFeatures()), _ids(whole.getFeatures())
            assert read.featureCount() == len(shown) and whole.featureCount() == len(stored)
            assert _ids(read.selectedFeatures()) == read.selectedFeatureIds() == arguments.get("selected", [])
            assert (read.isEditable(), read.hasSpatialIndex()) == ("unsaved" in arguments, 2 if "indexed" in arguments else 1)
            assert (read.id(), read.name(), read.providerType(), read.crs()) == ("shops", "shops", "memory", "EPSG:2154")
            if "calculated" in arguments:
                assert [feature["big"] for feature in read.getFeatures()] == [feature["pop"] > 15 for feature in read.getFeatures()]
            return found

    assert in_worker(plugin, work) == (shown, stored)
    assert PROJECT.calls == []  # neither the worker, nor the main thread for it
    assert shops.answers["subsetString"]() == ('"id" NOT IN (2)' if arguments.get("hidden") == [2] else
                                               '"id" NOT IN (1)' if "hidden" in arguments else "")
    assert plugin.refusal.own_reading(shops) is shops  # the main thread reads the layer


def test_the_selection_of_the_layer_is_that_of_when_the_task_was_created(plugin):
    """B3: features selected in the layer when the task was given none."""
    shops = Layer(PROJECT, "shops", hidden=[3], selected=[1, 3])
    task = plugin.facts.capture_layer_facts(read=["shops"])
    shops.selected = {2}
    PROJECT.calls.clear()
    read = in_worker(plugin, lambda: plugin.refusal.own_reading(shops))
    assert in_worker(plugin, lambda: _ids(read.selectedFeatures())) == [1]  # QGIS too leaves out what the subset hides
    assert PROJECT.calls == [] and task is not None


@pytest.mark.parametrize("known", [True, False], ids=["read by a task, without its features", "read by no task"])
@pytest.mark.parametrize("asked", ["own_reading", "memory_copy"])
def test_the_main_thread_takes_what_no_task_took(plugin, known, asked):
    """A: a memory layer read in a worker whose task did not take its features."""
    shops = Layer(PROJECT, "shops", hidden=[2])
    task = plugin.facts.capture_layer_facts() if known else None
    PROJECT.calls.clear()
    found = in_worker(plugin, lambda: _ids(getattr(plugin.refusal, asked)(shops).getFeatures()))
    assert found == ([1, 3] if asked == "own_reading" else [1, 2, 3])
    assert PROJECT.calls and PROJECT.calls_of_the_worker() == [] and (task is not None) is known


def test_a_layer_that_cannot_be_taken_is_refused_in_a_text_for_the_user(plugin, monkeypatch):
    """A: the main thread waits for this very task to end."""
    shops = Layer(PROJECT, "shops")
    task = plugin.facts.capture_layer_facts()
    PROJECT.calls.clear()
    monkeypatch.setattr(plugin.facts, "MAIN_THREAD_SECONDS", 2, raising=False)
    with pytest.raises(plugin.refusal.SourceSelectionError, match="The selection of 'shops' cannot be evaluated"):
        in_worker(plugin, lambda: _ids(plugin.refusal.memory_copy(shops).getFeatures()), served=False)
    assert PROJECT.calls == [] and task is not None


def test_a_canceled_task_does_not_wait_for_the_main_thread(plugin):
    shops = Layer(PROJECT, "shops")
    task = plugin.facts.capture_layer_facts()
    PROJECT.calls.clear()

    def work():
        with task.read_first(lambda: True):
            return plugin.refusal.own_reading(shops)

    with pytest.raises(plugin.refusal.SourceSelectionError):
        in_worker(plugin, work)
    assert PROJECT.calls == []


def test_a_joined_layer_was_taken_with_the_layer_it_is_joined_to(plugin):
    """B2: a file too, joined to a memory layer: QGIS made a source of both in the worker, at each reading."""
    towns = Layer(PROJECT, "towns", pop=(7, 8))
    shops, stock = Layer(PROJECT, "shops", joined=towns), Layer(PROJECT, "stock", provider="ogr", joined=towns)
    task = plugin.facts.capture_layer_facts(read=["shops", "stock"])
    for layer in (shops, stock):
        PROJECT.calls.clear()
        found = in_worker(plugin, lambda: list(plugin.refusal.own_reading(layer).getFeatures()))
        assert [feature["of_the_join"] for feature in found] == [7, 8, None]
        assert PROJECT.calls == []
    assert task is not None


@pytest.mark.parametrize("provider", ["memory", "ogr"])
def test_the_memory_layer_an_expression_looks_into_is_read_where_it_lives(plugin, provider):
    """B4: aggregate(), overlay_*() and the like read the layer in the thread that evaluates them."""
    Layer(PROJECT, "towns", pop=(15, 40))
    shops = Layer(PROJECT, "shops", provider=provider)
    task = plugin.facts.capture_layer_facts(read=["shops"])

    def kept(text):
        with task.read_first():
            return _ids(plugin.refusal.read_features(shops, Request(Expression(text))))

    PROJECT.calls.clear()
    assert in_worker(plugin, lambda: kept("\"pop\" > aggregate('towns')")) == [2, 3]
    of_towns = [call for call in PROJECT.calls if call[0] == "towns"]
    assert of_towns and all(main for _label, _what, main in of_towns)
    first = Request(Expression("\"pop\" > aggregate('towns')"))
    first.setLimit(1)
    assert in_worker(plugin, lambda: _ids(plugin.refusal.read_features(shops, first))) == [2]
    PROJECT.calls.clear()
    assert in_worker(plugin, lambda: kept('"pop" > 25')) == [3]  # one that looks into nothing stays in the worker
    assert [call for call in PROJECT.calls if call[2] or call[0] == "towns" or provider == "memory"] == []


@pytest.mark.parametrize("provider", ["memory", "ogr"])
def test_a_calculated_field_that_looks_into_a_memory_layer_is_read_where_it_lives(plugin, provider):
    """B2 and B4 together."""
    Layer(PROJECT, "towns", pop=(15, 40))
    shops = Layer(PROJECT, "shops", provider=provider, calculated={"big": "\"pop\" > aggregate('towns')"})
    task = plugin.facts.capture_layer_facts(read=["shops"])
    PROJECT.calls.clear()
    found = in_worker(plugin, lambda: [feature["big"] for feature in plugin.refusal.own_reading(shops).getFeatures()])
    assert found == [False, True, True] and task is not None
    assert {call[0] for call in PROJECT.calls} == {"towns"} and PROJECT.calls_of_the_worker() == []


def test_calculated_fields_are_never_read_twice_from_one_source(plugin, monkeypatch):
    """QGIS 4.3 and 4.4 crash on the second reading: each has its own, the main thread makes one more when none is left."""
    shops = Layer(PROJECT, "shops", calculated={"big": '"pop" > 15'})
    monkeypatch.setattr(plugin.reading, "CALCULATED_READINGS", 2, raising=False)
    task = plugin.facts.capture_layer_facts(read=["shops"])
    PROJECT.calls.clear()
    reading = in_worker(plugin, lambda: plugin.refusal.own_reading(shops))
    for number in range(1, 5):
        assert in_worker(plugin, lambda: _ids(reading.getFeatures())) == [1, 2, 3]
        assert PROJECT.calls == [("shops", "a source of features", True)] * max(0, number - 2)
    assert task is not None


def test_a_file_layer_is_read_by_the_worker_itself(plugin):
    zones, shops = Layer(PROJECT, "zones", provider="ogr"), Layer(PROJECT, "shops")
    task = plugin.facts.capture_layer_facts(read=["zones", "shops"])
    assert in_worker(plugin, lambda: plugin.refusal.own_reading(zones)) is zones
    assert task.facts(zones).reading is None and task.facts(shops).reading is not None


def test_the_main_thread_still_copies_the_layer(plugin):
    """unfiltered_copy called there: a second layer that the provider hands its features over to, as before."""
    shops = Layer(PROJECT, "shops", hidden=[2])
    shops.answers["source"] = "Point?crs=EPSG:2154&index=yes"
    copy = plugin.refusal.memory_copy(shops)
    assert copy.made == ("Point?crs=EPSG:2154&", "shops (unfiltered)", "memory") and copy.crs() == "EPSG:2154"
    assert ("provider of shops", "asked for its features", True) in PROJECT.calls


def test_only_the_layers_the_task_reads_are_taken(plugin):
    shops, other = Layer(PROJECT, "shops"), Layer(PROJECT, "other")
    task = plugin.facts.capture_layer_facts([shops], read=["shops"])  # given, as the source is, and of the project
    assert len(task) == 2 and task.facts(other).reading is None
    assert [call[:2] for call in PROJECT.calls].count(("shops", "a source of features")) == 1


def test_an_export_writes_a_layer_of_its_own(plugin):
    """C: QGIS writes a layer, not a reading; its style and metadata are read where the layer lives."""
    shops = Layer(PROJECT, "shops", hidden=[2])
    task = plugin.facts.capture_layer_facts(read=["shops"])
    PROJECT.calls.clear()
    layer = in_worker(plugin, lambda: plugin.facts.layer_to_export(shops))
    assert isinstance(layer, NewLayer) and not layer.on_main and layer.made == ("Point", "shops", "memory")
    assert (_ids(layer.features), layer.style, layer._metadata, layer.crs()) == (
        [1, 3], ["the style"], "the metadata", "EPSG:2154")
    assert layer.dataProvider().fields().names() == ["id", "pop"]
    assert PROJECT.calls == [("shops", "exportNamedStyle", True), ("shops", "metadata", True)] and task is not None


def test_a_value_its_field_refuses_loses_no_feature(plugin):
    """An edit not saved: QGIS adds the features before it, and stops there without a word."""
    shops = Layer(PROJECT, "shops", unsaved=[-1])
    shops.stored[1].values["pop"] = "too long"
    task = plugin.facts.capture_layer_facts(read=["shops"])
    layer = in_worker(plugin, lambda: plugin.refusal.own_layer(shops))
    assert (_ids(layer.features), _ids(layer.not_saved)) == ([1], [2, 3, -1])  # read all the same, as they were
    with pytest.raises(ValueError, match=r"shops: String of length 8 exceeds maximum field length \(4\)"):
        in_worker(plugin, lambda: plugin.facts.layer_to_export(shops))
    exporter = importlib.import_module(f"{_PKG}.core.export.layer_exporter")
    result = in_worker(plugin, lambda: exporter.LayerExporter(PROJECT).export_single_layer(
        "shops", "/nowhere/shops.geojson", None, "GeoJSON", None, False))
    assert (result.success, result.error_message) == (False, "shops: String of length 8 exceeds maximum field length (4)")
    assert task is not None


def test_the_style_of_an_export_is_written_by_the_layer_of_the_project(plugin):
    """It holds the relations of the project, that a layer made for the export has not."""
    shops, zones = Layer(PROJECT, "shops"), Layer(PROJECT, "zones", provider="ogr")
    exporter = importlib.import_module(f"{_PKG}.core.export.layer_exporter")
    task = plugin.facts.capture_layer_facts(read=["shops", "zones"])
    given = []

    def write(layers):
        given.append((layers, on_main()))
        return True

    def work(*names):
        return exporter.write_styles(write, [exporter.find_export_layer(
            PROJECT, {"layer_id": name, "layer_name": name}, None) for name in names])
    assert in_worker(plugin, lambda: work("shops", "zones")) is in_worker(plugin, lambda: work("zones")) is True
    assert given == [([shops, zones], True), ([zones], False)]  # that of a file alone is written by the worker, as before
    assert exporter.write_styles(write, [shops]) and given[-1] == ([shops], True) and task is not None


def test_an_export_without_the_main_thread_has_its_data_and_no_style(plugin, monkeypatch):
    shops = Layer(PROJECT, "shops")
    exporter = importlib.import_module(f"{_PKG}.core.export.layer_exporter")
    task = plugin.facts.capture_layer_facts(read=["shops"])
    monkeypatch.setattr(plugin.facts, "MAIN_THREAD_SECONDS", 2, raising=False)
    assert in_worker(plugin, lambda: exporter.write_styles(
        pytest.fail, [plugin.refusal.own_reading(shops)]), served=False) is False and task is not None


# --- the tasks that read one layer: the dock, a custom selection, a cross filter, the registration ------------------------

LOOKING = {"the query of a virtual layer": "virtual", "the subset of a memory layer": "memory"}


def _run(plugin, task, canceled=False):
    """``task.run()`` in a worker."""
    task.canceled = canceled
    PROJECT.calls.clear()
    return in_worker(plugin, task.run)


def _read_for(plugin, name, features):
    """The features, and that ``name`` was read for them on the main thread alone."""
    assert ("towns", "read by QGIS for a query or a subset", True) in PROJECT.calls
    assert PROJECT.calls_of_the_worker() == []
    return _ids(features)


@pytest.mark.parametrize("provider", LOOKING.values(), ids=LOOKING)
def test_a_read_of_the_dock_looks_into_a_memory_layer_on_the_main_thread(plugin, provider):
    """The reads of the dock, the zoom on the filtered layers and the numbers beside the layers to filter."""
    Layer(PROJECT, "towns")
    shown = Layer(PROJECT, "shown", provider=provider, looks_into="towns")
    reads = importlib.import_module(f"{_PKG}.adapters.qgis.async_query")
    task = reads.SnapshotQueryTask("read", shown, lambda read: list(read.features(Request())), None)
    assert _run(plugin, task) is True and _read_for(plugin, "towns", task.result) == [1, 2, 3]
    source = reads._worker_source(shown)
    other = reads.SnapshotQueryTask("read", Layer(PROJECT, "plain"), lambda read: list(read.features(Request(), source)), None)
    assert _run(plugin, other) is True and _read_for(plugin, "towns", other.result) == [1, 2, 3]


@pytest.mark.parametrize("provider", ["memory", "ogr", "virtual"])
def test_a_layer_that_looks_into_none_is_read_by_the_worker(plugin, provider):
    """Its own features were taken with the source: the main thread has nothing to do."""
    if provider != "virtual":
        Layer(PROJECT, "towns")
    shown = Layer(PROJECT, "shown", provider=provider, hidden=[2])  # without a memory layer, a virtual one reads files
    reads = importlib.import_module(f"{_PKG}.adapters.qgis.async_query")
    task = reads.SnapshotQueryTask("read", shown, lambda read: list(read.features(Request())), None)
    assert _run(plugin, task) is True and _ids(task.result) == [1, 3] and PROJECT.calls == []


@pytest.mark.parametrize("provider", LOOKING.values(), ids=LOOKING)
def test_a_custom_selection_looks_into_a_memory_layer_on_the_main_thread(plugin, provider, monkeypatch):
    Layer(PROJECT, "towns")
    shown = Layer(PROJECT, "shown", provider=provider, looks_into="towns")
    logging = _module(f"{_PKG}.infrastructure.logging", get_logger=lambda _name: types.SimpleNamespace(
        info=print, debug=print, warning=print, error=print))
    monkeypatch.setitem(sys.modules, logging.__name__, logging)
    monkeypatch.setattr(importlib.import_module(f"{_PKG}.adapters.qgis.async_query"), "worker_expression_context",
                        lambda _layer, _text: Context())
    module = importlib.import_module(f"{_PKG}.core.tasks.expression_evaluation_task")
    task = module.ExpressionEvaluationTask("selection", shown, '"pop" > 15')
    assert _run(plugin, task) is True and _read_for(plugin, "towns", task.result_features) == [2, 3]


def test_a_read_that_is_canceled_does_not_wait_for_the_main_thread(plugin):
    Layer(PROJECT, "towns")
    reads = importlib.import_module(f"{_PKG}.adapters.qgis.async_query")
    source = reads._worker_source(Layer(PROJECT, "shown", looks_into="towns"))

    def compute(task):
        task.canceled = True  # as it reads
        return list(source.getFeatures(Request()))
    task = reads.SnapshotQueryTask("read", Layer(PROJECT, "plain"), compute, None)
    assert _run(plugin, task) is False and isinstance(task.error, TimeoutError) and PROJECT.calls == []


def test_what_an_iterator_left_early_holds_goes_back_to_the_main_thread(plugin, monkeypatch):
    """A limit reached: the iterator of QGIS is let go where it was made."""
    Layer(PROJECT, "towns")
    reads = importlib.import_module(f"{_PKG}.adapters.qgis.main_thread_reads")
    monkeypatch.setattr(reads, "BATCH", 1)
    closed = []
    monkeypatch.setattr(reads._Iteration, "close", lambda _iteration: closed.append(on_main()), raising=False)
    source = reads.worker_source(Source(Layer(PROJECT, "shown", looks_into="towns")), PROJECT.named("shown"))

    def work():
        features = source.getFeatures(Request())
        found = next(features).id()
        features.close()
        return found
    assert in_worker(plugin, work) == 1 and closed == [True]


@pytest.mark.parametrize("provider", LOOKING.values(), ids=LOOKING)
def test_the_registration_does_without_the_values_of_a_layer_that_looks_into_another(plugin, provider):
    """They are asked for when a task that reads them does it on the main thread."""
    Layer(PROJECT, "towns")
    reading = plugin.reading.capture_layer_readings([Layer(PROJECT, "shown", provider=provider, looks_into="towns")])["shown"]
    plain = plugin.reading.capture_layer_readings([Layer(PROJECT, "plain", hidden=[2])])["plain"]
    PROJECT.calls.clear()
    with pytest.raises(RuntimeError, match="Layer shown has no feature source"):
        in_worker(plugin, lambda: _ids(reading.getFeatures(Request())))
    assert in_worker(plugin, lambda: _ids(plain.getFeatures(Request()))) == [1, 3] and PROJECT.calls == []


@pytest.mark.parametrize("provider", ["memory", "ogr"])
def test_the_registration_proves_a_key_from_what_was_taken_of_the_layer(plugin, provider):
    """A LayerReading was asked for its thread, as a layer is: no key was proven, the feature id was registered."""
    probe = importlib.import_module(f"{_PKG}.adapters.qgis.source_capability_probe")
    reading = plugin.reading.capture_layer_readings([Layer(PROJECT, "towns", provider=provider, pop=(10, 10, 20))])["towns"]
    PROJECT.calls.clear()
    assert in_worker(plugin, lambda: [probe.key_field_is_unique(reading, name) for name in ("id", "pop")]) == [True, False]
    assert PROJECT.calls == []


def test_the_layers_of_a_task_come_in_as_what_stands_for_them(plugin):
    """Where the worker takes them of the project: the targets of a filter, the layers of an export."""
    shops, zones = Layer(PROJECT, "shops"), Layer(PROJECT, "zones", provider="ogr")
    organizer = importlib.import_module(f"{_PKG}.core.services.layer_organizer")
    exporter = importlib.import_module(f"{_PKG}.core.export.layer_exporter")
    task = plugin.facts.capture_layer_facts(read=["shops", "zones"])
    context = organizer.LayerOrganizationContext("filter", {}, PROJECT)

    def work():
        for name in ("shops", "zones"):
            yield organizer.LayerOrganizer(log_to_qgis=False)._resolve_layer({}, name, name, context, None)
            yield exporter.find_export_layer(PROJECT, {"layer_id": name, "layer_name": name}, None)
            yield exporter.LayerExporter(PROJECT).get_layer_by_name(name)

    PROJECT.calls.clear()
    found = in_worker(plugin, lambda: list(work()))
    reading = task.facts(shops).reading
    assert found == [reading] * 3 + [zones] * 3
    assert PROJECT.calls == [("shops", "name", True), ("zones", "name", True)] * 2  # by its name: all are asked theirs


def test_what_is_applied_in_finished_is_applied_to_the_layers_of_the_project(plugin):
    """The end of run(), with the real method: a subset is set on a layer, not on what stands for it."""
    shops, zones = Layer(PROJECT, "shops"), Layer(PROJECT, "zones", provider="ogr")
    task = plugin.facts.capture_layer_facts(read=["shops", "zones"])
    tree = ast.parse((ROOT / "core" / "tasks" / "filter_task.py").read_text(encoding="utf-8"))
    method = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "_give_layers_back")
    namespace = {"project_layer": plugin.domain.project_layer}
    exec(compile(ast.Module(body=[method], type_ignores=[]), "filter_task.py", "exec"), namespace)
    read = in_worker(plugin, lambda: plugin.refusal.own_reading(shops))
    run = types.SimpleNamespace(source_layer=read, layers={"memory": [[read, {"layer": read}]], "ogr": [[zones, {}]]},
                                _pending_subset_requests=[(read, '"id" = 1'), (zones, "")])
    namespace["_give_layers_back"](run)
    assert run.source_layer is shops and run.layers == {"memory": [[shops, {"layer": shops}]], "ogr": [[zones, {}]]}
    assert run._pending_subset_requests == [(shops, '"id" = 1'), (zones, "")] and task is not None
