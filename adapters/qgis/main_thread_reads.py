# -*- coding: utf-8 -*-
"""
The features of a memory layer that QGIS looks for by itself, read on the main thread (2026-12-28).

What the worker of a filter reads of its source and of its targets is taken when the task is created
(infrastructure/utils/layer_reading.py). But QGIS goes and reads a layer of the project by itself, in the thread that
asks: an expression that looks into it (``aggregate('towns', ...)``, ``overlay_within('towns')``, ``sum("pop")``), a
calculated field or a subset made of one, a layer joined to it, the query of a virtual layer. (Since QGIS 3.30
``get_feature()`` and ``layer_property()`` alone go to the main thread by themselves.) A memory layer read this way was
read where the main thread changes it. So these are read on the main thread, a slice of SLICE seconds at a time: the
user goes on in between. The rest of the reading, and every other expression, stays in the worker.
"""
import re
import time
from itertools import islice

try:
    from ...filtermate_core.domain.layer_facts import in_a_worker, layer_features, not_for_workers
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.layer_facts import in_a_worker, layer_features, not_for_workers

SLICE = 0.02  # seconds
BATCH = 1000  # features handed over at once

_TAKES_ITS_LAYER = ('aggregate', 'get_feature', 'get_feature_by_id', 'layer_property')  # and overlay_*
# On the layer the expression is read in
_AGGREGATES = ('array_agg', 'collect', 'concatenate', 'concatenate_unique', 'count', 'count_distinct', 'count_missing',
               'iqr', 'majority', 'max_length', 'maximum', 'mean', 'median', 'min_length', 'minimum', 'minority', 'q1',
               'q3', 'range', 'stdev', 'sum')
# In the text of an expression as QGIS writes it: a value, a field, or a call with the text it begins with
_CALLS = re.compile(r"""'(?:''|[^'])*'|"(?:""|[^"])*"|(\w+)\(('(?:''|[^'])*')?""")


def on_main_thread(function, *args):
    """infrastructure.utils.layer_facts.on_main_thread."""
    try:
        from ...infrastructure.utils import layer_facts
    except ImportError:  # loaded outside the plugin package (unit tests)
        from infrastructure.utils import layer_facts
    return layer_facts.on_main_thread(function, *args)


def looks_into(expression, names, layer_id=None):
    """Whether evaluating ``expression`` may read the features of a layer that ``names`` holds.

    Args:
        expression: Its text.
        names: Ids and names of layers; None: not known, it may be any.
        layer_id: The id of the layer the expression is read in.

    Returns:
        bool: True too when the layer is not written in the text (a variable, a relation, a function of another plugin).
    """
    if not expression or names is not None and not names:
        return False
    from qgis.core import QgsExpression
    from .async_query import _SAFE_FUNCTIONS
    parsed = QgsExpression(expression)
    if parsed.hasParserError() or set(parsed.referencedFunctions()) <= _SAFE_FUNCTIONS:
        return False
    if names is None:
        return True
    written = {QgsExpression.quotedString(name) for name in names}
    for call, first in _CALLS.findall(parsed.dump()):
        if not call or call == 'var' or call in _SAFE_FUNCTIONS:
            continue
        if first and (call in _TAKES_ITS_LAYER or call.startswith('overlay_')):
            if first in written:
                return True
        elif call not in _AGGREGATES or layer_id is None or layer_id in names:
            return True
    return False


def needs_main_thread(expression, layer_id=None):
    """Whether this is a worker, where evaluating ``expression`` may read a layer its task keeps from it (looks_into)."""
    return in_a_worker() and looks_into(expression, not_for_workers(), layer_id)


def read_on_main(layer, names):
    """What QGIS reads a layer of ``names`` for when it reads ``layer``, from a source taken before too (main thread).

    Returns:
        tuple: Whether every reading does (the query of a virtual layer, the subset of a memory layer), and the names of
        the fields that do: all those that are not of the provider when one does, they may read one another.
    """
    if not names:
        return False, set()
    provider = layer.providerType()
    if provider == 'virtual' or provider == 'memory' and looks_into(layer.subsetString(), names, layer.id()):
        return True, set()
    fields = layer.fields()
    joined = [join.joinLayer() for join in layer.vectorJoins()]
    if not (any(looks_into(layer.expressionField(index), names, layer.id()) for index in range(fields.count()))
            or any(other is not None and any(read_on_main(other, names)) for other in joined)):
        return False, set()
    return False, set(fields.names()) - set(layer.dataProvider().fields().names())


def evaluated(expression, context, features, on_main):
    """``(feature, value, error)`` for each of ``features``: ``expression`` evaluated in ``context``.

    Args:
        expression: A parsed QgsExpression. It is prepared here: QGIS already reads the layers then.
        context: Its QgsExpressionContext, whose feature is changed.
        features: The features, read in the calling thread.
        on_main: What looks_into said of the expression: evaluated on the main thread, else where this is called.

    Yields:
        tuple: The feature, the value, and the evaluation error (None without one).
    """
    evaluation = _Evaluation(expression, context)
    if not on_main:
        for feature in features:
            yield (feature,) + evaluation.value(feature)
        return
    features = iter(features)
    batch = list(islice(features, BATCH))
    while batch:
        values = on_main_thread(evaluation.values, batch)
        for feature, (value, error) in zip(batch, values):
            yield feature, value, error
        batch = batch[len(values):] + list(islice(features, len(values)))


class _Evaluation:
    def __init__(self, expression, context):
        from qgis.core import QgsExpression
        self._expression, self._context, self._prepared = QgsExpression(expression), context, False

    def value(self, feature):
        if not self._prepared:
            self._expression.prepare(self._context)
            self._prepared = True
        self._context.setFeature(feature)
        value = self._expression.evaluate(self._context)
        return value, self._expression.evalErrorString() if self._expression.hasEvalError() else None

    def values(self, features):
        """The values of the first ``features``, at least one, for a slice of time."""
        values, end = [], time.monotonic() + SLICE
        for feature in features:
            values.append(self.value(feature))
            if time.monotonic() > end:
                break
        return values


def is_true(value):
    """Whether QGIS keeps a feature for this value of its filter (QVariant.toBool)."""
    if isinstance(value, str):
        return value.lower() not in ('', '0', 'false')
    return isinstance(value, (bool, int, float)) and bool(value)  # NULL, a list, a date: no


def features_of(source, request, on_main=False, expression_on_main=False):
    """``source.getFeatures(request)`` in the worker of a filter.

    Args:
        source: A source of features any thread may read (QgsVectorLayerFeatureSource), or a layer.
        request: The QgsFeatureRequest.
        on_main: The source reads a memory layer of the project to answer it: read on the main thread.
        expression_on_main: The filter expression of the request does (looks_into).

    Returns:
        The iterator of QGIS, or a generator.
    """
    if expression_on_main:
        return _kept(source, request, on_main)
    return _read_on_main(source, request) if on_main else layer_features(source, request)


def _kept(source, request, on_main):
    """The features the expression of ``request`` keeps, evaluated out of the iterator of QGIS."""
    from qgis.core import QgsExpressionContext, QgsFeatureRequest
    from .async_query import _has_flag
    every, limit, kept = QgsFeatureRequest(request), request.limit(), 0
    every.disableFilter()
    every.setLimit(-1)
    # With the geometry and all the fields: what the expression reads may not be what is asked for
    exact = QgsFeatureRequest.Flag.ExactIntersect
    every.setFlags(exact if _has_flag(request.flags(), exact) else QgsFeatureRequest.Flag.NoFlags)
    for feature, value, error in evaluated(request.filterExpression(), QgsExpressionContext(request.expressionContext()),
                                           features_of(source, every, on_main), True):
        if error is None and is_true(value):
            yield feature
            kept += 1
            if kept == limit:
                return


class _OnMain:
    """A source of features read on the main thread for the worker that asks."""

    def __init__(self, source):
        self._source = source

    def __getattr__(self, name):
        return getattr(self._source, name)

    def getFeatures(self, request):  # noqa: N802 - QGIS name
        return _read_on_main(self._source, request)


def worker_source(source, layer):
    """``source``, a source of the features of ``layer`` made here on the main thread, as a worker may read it.

    Read on the main thread when QGIS reads a memory layer of the project to answer it: the query of a virtual layer,
    the subset of a memory layer. For the tasks that read one source; that of a filter reads a FeatureReading.
    """
    provider = layer.providerType()
    if provider == 'virtual' or provider == 'memory' and looks_into(layer.subsetString(), None):
        from qgis.core import QgsProject
        from ...infrastructure.utils.layer_facts import memory_layer_names
        names = memory_layer_names([layer, *QgsProject.instance().mapLayers().values()])
        if read_on_main(layer, names)[0]:
            return _OnMain(source)
    from ...infrastructure.utils.layer_reading import with_its_variables
    return with_its_variables(source, layer)


class _Iteration:
    def __init__(self, source, request):
        self._source, self._request, self._iterator = source, request, None

    def features(self):
        """The next features, for a slice of time, and whether there may be more."""
        if self._iterator is None:
            self._iterator = self._source.getFeatures(self._request)
        found, end = [], time.monotonic() + SLICE
        for feature in self._iterator:
            found.append(feature)
            if time.monotonic() > end or len(found) == BATCH:
                return found, True
        self._iterator = None
        return found, False

    def close(self):
        self._iterator = None


def _read_on_main(source, request):
    iteration, more = _Iteration(source, request), True
    try:
        while more:
            found, more = on_main_thread(iteration.features)
            yield from found
    finally:
        if more:  # given up: the iterator goes where it was made
            on_main_thread(iteration.close)
