# -*- coding: utf-8 -*-
"""
A spatial filter refused for its source, before any target layer is touched.

2026-11-12: when the source filter expression kept no feature (or could not be
read), the SpatiaLite and OGR source preparations fell back to every feature
of the source layer: the source showed 0 features while the targets kept all
that touched the whole source, with a warning in the log only. PostgreSQL
writes the source filter into its EXISTS sub-query, so a source that keeps
nothing never matches there. The file backends now refuse the filter with
this error, shown to the user, instead of using the whole layer; nothing is
filtered, the source keeps its previous filter too.

The message names the selection, which these preparations read
(FilterEngineTask._source_selection_qgis_expression), not the source filter:
under AND NOT the source filter of a selection keeping nothing, NOT (x), keeps
every feature.

The requests that read the features an expression keeps, in the variables of
a layer, are built here too (with_layer_context): by these preparations, the
PostgreSQL source selection, EXPLORING and the public API; the copy of a layer
without its subset these readings use (unfiltered_copy); and what a worker reads
in place of a memory layer of the project (own_reading, own_layer, read_features).
"""
import logging
import re

try:
    from ...filtermate_core.domain.layer_facts import (
        Reading, in_a_worker, layer_features, name_of, provider_key_of, reading_of, source_of,
    )
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.layer_facts import (
        Reading, in_a_worker, layer_features, name_of, provider_key_of, reading_of, source_of,
    )

logger = logging.getLogger('FilterMate.Adapters.Backends.SourceRefusal')

# task_parameters key: the context of the source layer, read on the main thread
# when the filter task is created (FilterEngineTask.__init__).
SOURCE_CONTEXT_KEY = '_source_expression_context'


class SourceSelectionError(ValueError):
    """The source features of a spatial filter cannot be determined.

    The message is translated and meant for the user. The geometry preparation
    lets it through its backend fallbacks (none of them may use the whole
    source layer instead) and the filtering orchestrator shows it.
    """


def source_selection_refusal(layer_name: str, unreadable: bool = False) -> SourceSelectionError:
    """The error for a source selection that keeps no feature, or that cannot be read.

    Args:
        layer_name: Name of the source layer.
        unreadable: True when the expression cannot be parsed or evaluated.

    Returns:
        SourceSelectionError: To raise.
    """
    from qgis.PyQt.QtCore import QCoreApplication
    if unreadable:
        text = QCoreApplication.translate(
            'SourceSelection',
            "The selection of '{0}' cannot be evaluated: nothing was filtered.")
    else:
        text = QCoreApplication.translate(
            'SourceSelection',
            "The selection of '{0}' keeps no feature: nothing was filtered.")
    return SourceSelectionError(text.format(layer_name))


def unread_feature_ids(features, feature_ids) -> list:
    """The ids, among ``feature_ids`` (those of ``features``, sent beside them), of the features that answer no more."""
    read = set()
    for feature in features:
        try:
            read.add(feature.id())
        except (RuntimeError, AttributeError):  # deleted by QGIS meanwhile, or no feature
            pass
    return [feature_id for feature_id in feature_ids if feature_id not in read]


def ids_may_change(layer) -> bool:
    """adapters.qgis.source_capability_probe.renumbers_ids: the features of these ids are not read again."""
    try:
        from ..qgis.source_capability_probe import renumbers_ids
    except ImportError:  # loaded outside the plugin package (unit tests)
        return False
    return renumbers_ids(layer)


def unread_features_warning(layer_name: str, count: int) -> str:
    """What is said of a filter made without ``count`` source features that could not be read.

    2026-12-27: they were left out with a line in the log, and the smaller
    result looked complete. A feature without geometry is not one of them:
    nothing meets it, the result without it is the same. Said once, in the
    message bar and beside the counts (FilterEngineTask._note_result).
    """
    from qgis.PyQt.QtCore import QCoreApplication
    return QCoreApplication.translate(
        'SourceSelection',
        "{0}: {1} selected feature(s) could not be read. The filter was made without them.").format(
            layer_name, f"{count:,}")


def layer_context(layer):
    """The global, project and layer variables of ``layer`` (QgsExpressionContext).

    The project scope reads the project: for a worker it is read on the main
    thread (FilterEngineTask.__init__ keeps the source layer's under
    SOURCE_CONTEXT_KEY), or as the main thread waits. 2026-12-30: read in the
    worker, QGIS could crash when a layer came or left meanwhile
    (infrastructure/utils/layer_facts.where_it_lives).

    Raises:
        TimeoutError: In a worker, that the main thread did not answer, or whose task is canceled.
    """
    if isinstance(layer, Reading):
        layer = layer.layer
    if not in_a_worker():
        return _context_now(layer)
    try:
        from ...infrastructure.utils.layer_facts import where_it_lives
    except ImportError:  # loaded outside the plugin package (unit tests)
        from infrastructure.utils.layer_facts import where_it_lives
    return where_it_lives(_context_now, layer)


def _context_now(layer):
    from qgis.core import QgsExpressionContext, QgsExpressionContextUtils
    return QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(layer))


def with_layer_context(request, layer, context=None):
    """``request`` with the global, project and layer variables of ``layer``.

    A QgsFeatureRequest filtered by an expression has no context of its own:
    ``"pop" > @seuil`` reads the variable as NULL and keeps no feature, and
    ``$area`` is planar, in the units of the layer CRS, where QGIS measures on
    the ellipsoid of the project (2026-11-12).

    ``layer`` is the layer whose variables the expression reads: the source
    layer also when its features are read through a copy without its subset
    (2026-11-13: the copy, out of the project, has none of its layer variables,
    and another @layer_name / @layer_id).

    Args:
        request: A QgsFeatureRequest, changed and returned.
        layer: The layer whose context the expression is evaluated in.
        context: The context of ``layer`` read before (layer_context, on the
            main thread); a copy of it is used. None, or the context of
            another layer: read now.

    Returns:
        QgsFeatureRequest: ``request``.
    """
    from qgis.core import QgsExpressionContext
    if context is not None and context.variable('layer_id') == layer.id():
        request.setExpressionContext(QgsExpressionContext(context))
    else:
        request.setExpressionContext(layer_context(layer))
    return request


def unfiltered_copy(layer):
    """A second layer on the data source of ``layer``, without its subset; None when it cannot be opened.

    The subset is removed from the URI (as OGRExpressionBuilder._unfiltered_target
    does). The layer of the project is never touched: its subset stays on the
    map, and nothing is left without a filter when the reading fails. The copy
    is made in the thread that reads it, out of the project, and is never kept
    (a layer made in a worker must not outlive it); it has none of the layer's
    variables (with_layer_context). No default style is read and no CRS is
    asked for: only its features are read. A memory layer opened again is a
    new, empty one: it is given the features of the other (memory_copy).

    Read by the SpatiaLite source preparation (spatialite/filter_executor) and,
    since 2026-11-18, by the hybrid subsets of a filter that replaces the
    subset or is ORed with it (native_filter_translation._hybrid_subset).
    """
    try:
        from qgis.core import QgsProviderRegistry, QgsVectorLayer
        provider = provider_key_of(layer)
        if provider == 'memory':
            return memory_copy(layer)
        registry = QgsProviderRegistry.instance()
        parts = dict(registry.decodeUri(provider, layer.source()))
        for key in ('subset', 'sql', 'filter'):
            parts.pop(key, None)
        uri = registry.encodeUri(provider, parts) if parts else layer.source()
        if provider == 'postgres':
            uri = _with_key_check_of(layer.source(), uri)
        options = QgsVectorLayer.LayerOptions(False, False)
        options.skipCrsValidation = True
        clone = QgsVectorLayer(uri, f"{layer.name()} (unfiltered)", provider, options)
        if clone.isValid() and clone.subsetString():
            clone.setSubsetString('')
        if clone.isValid() and not clone.subsetString():
            return clone
    except Exception as exc:  # nosec B110 - read through the layer instead, or not at all
        logger.debug(f"Unfiltered reading of {layer.name()} unavailable: {exc}")
    logger.warning(f"{layer.name()} cannot be read without its current filter")
    return None


def memory_copy(layer):
    """A second memory layer with the features of ``layer``, those its subset hides too; None when it cannot be made.

    2026-12-16: read through its subset, a layer combined by « Add » or « Replace » with Disjoint got the features the
    subset hid without a test, those that meet the source among them. The provider hands its features over as
    QgsVectorLayer.clone() makes it do (same feature ids, shared until one side changes), without the style and the
    joins of the layer, which are not read in a worker.

    2026-12-28: in a worker, what was taken of the layer on the main thread (layer_reading.FeatureReading.unfiltered),
    when the task was created or now: no layer, but all that reads features takes it for one. The provider of the
    project was asked there, and its features are a map of Qt that both layers share until one of them changes: the
    main thread, saving the edits of the layer, writes in it while it is alone to hold it, and the worker took it
    meanwhile.

    Without its spatial index: « index=yes » in the source makes an empty one, which QGIS fills with the features handed
    over from a version after 3.44 only. Before, the copy found nothing in a rectangle (so does a clone()); after, it
    took 1.5 s for 300,000 points.
    """
    read = own_reading(layer)
    if isinstance(read, Reading):
        return read.unfiltered()
    try:
        from qgis.core import QgsVectorLayer
        source = re.sub(r'(?<=[?&])index=yes(?:&|$)', '', source_of(layer))
        copy = QgsVectorLayer(source, f"{name_of(layer)} (unfiltered)", 'memory')
        copy.dataProvider().handlePostCloneOperations(layer.dataProvider())
        if copy.crs() != layer.crs():  # the one the user gave the layer, its source keeps the first
            copy.setCrs(layer.crs())
        if copy.subsetString():
            copy.setSubsetString('')
        if copy.isValid() and not copy.subsetString():
            return copy
    except Exception as exc:  # nosec B110 - read through the layer instead, or not at all
        logger.debug(f"The features of {name_of(layer)} were not copied: {exc}")
    logger.warning(f"{name_of(layer)} cannot be read without its current filter")
    return None


def own_reading(layer):
    """What the features of ``layer`` are read from: ``layer``, but in a worker what was taken of it on the main thread
    when only that thread may read them (layer_reading.FeatureReading, 2026-12-28).

    A memory layer is one: its features were read where the main thread changes them, when the edits of the layer are
    saved meanwhile: some were missing, or read half written. A layer QGIS reads a memory layer for is another: one it
    is joined to, or that a calculated field looks into. The reading answers what a layer answers in Python; own_layer
    makes a layer of it for what QGIS reads itself.
    """
    if not in_a_worker():
        return layer
    try:
        from ...infrastructure.utils.layer_facts import worker_layer
    except ImportError:  # loaded outside the plugin package (unit tests)
        from infrastructure.utils.layer_facts import worker_layer
    return reading_of(layer) or worker_layer(layer)


def own_layer(layer):
    """``layer``, or a memory layer of this thread with the same features when own_reading gives no layer."""
    read = own_reading(layer)
    return read.to_layer() if isinstance(read, Reading) else read


def selected_features(layer):
    """``layer.selectedFeatures()``, also in a worker."""
    from qgis.core import QgsFeatureRequest
    read = own_reading(layer)
    if not in_a_worker() or isinstance(read, Reading):
        return read.selectedFeatures()
    return list(layer_features(read, QgsFeatureRequest().setFilterFids(read.selectedFeatureIds())))


def read_features(layer, request):
    """``layer.getFeatures(request)``, also in a worker: from own_reading, and with the filter expression evaluated on
    the main thread when it looks into a memory layer of the project (adapters/qgis/main_thread_reads.py)."""
    read = own_reading(layer)
    if not in_a_worker() or isinstance(read, Reading) or request.filterExpression() is None:
        return layer_features(read, request)
    from ..qgis.main_thread_reads import features_of, needs_main_thread
    return features_of(read, request, expression_on_main=needs_main_thread(
        request.filterExpression().expression(), request.expressionContext().variable('layer_id')))


def _with_key_check_of(source, uri):
    """``uri`` with the ``checkPrimaryKeyUnicity`` of the PostgreSQL URI ``source``.

    QGIS 3.22 drops it when it reads the URI back (3.44 keeps it): on a view
    whose layer says ``checkPrimaryKeyUnicity='0'``, each copy would count the
    distinct keys of the whole view again (review of 2026-11-18).
    """
    from qgis.core import QgsDataSourceUri
    name = 'checkPrimaryKeyUnicity'
    original, copy = QgsDataSourceUri(source), QgsDataSourceUri(uri)
    if not original.hasParam(name) or copy.hasParam(name):
        return uri
    copy.setParam(name, original.param(name))
    return copy.uri(False)  # an authcfg stays a reference, never expanded


def selection_request(expression, layer, context=None):
    """The request that reads the features ``expression`` keeps, in the variables of ``layer``.

    The QGIS text of a native subset may read ``@variables`` (folded into the
    subset with the global, project and layer values): the source features
    are read in the same values (with_layer_context).

    Args:
        expression: A parsed QgsExpression.
        layer: The source layer (not a copy of it: see with_layer_context).
        context: Its context read on the main thread (SOURCE_CONTEXT_KEY), if any.

    Returns:
        QgsFeatureRequest: Filtered by ``expression`` in the layer's context.
    """
    from qgis.core import QgsFeatureRequest
    return with_layer_context(QgsFeatureRequest(expression), layer, context)


def variable_values(expression, layer):
    """The values of the variables ``expression`` reads in the context of ``layer``: part of a cache key.

    2026-11-13: the features of an EXPLORING expression were cached by its
    text; after a change of @seuil the selection stayed that of the former
    value until the cache expired. Empty when the expression reads none.
    """
    from qgis.core import QgsExpression
    names = sorted(QgsExpression(expression or '').referencedVariables())
    if not names:
        return ()
    context = layer_context(layer)
    return tuple((name, repr(context.variable(name))) for name in names)
