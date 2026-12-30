# -*- coding: utf-8 -*-
"""
Layer reading for the task that registers the layers (2026-12-21).

The worker of ``LayersManagementEngineTask`` called the layers of the project: their fields, key, subset, display
expression, provider. A layer belongs to the main thread, which uses it meanwhile: QGIS 4.5 crashed in
``QgsVectorLayer::displayExpression()`` called from the worker ("double free or corruption").

:func:`capture_layer_readings` takes, on the main thread when the task is created, all the worker asks of a layer; a
:class:`LayerReading` answers it under the names of the accessors of the layer, so the helpers shared with the main
thread (``get_best_display_field``, ``stable_key_for_layer``...) read one or the other. What must read features (a
field has values, a key is unique) still does it in the worker, through the feature source QGIS makes for that
(``QgsVectorLayerFeatureSource``), which is independent of the layer.

``layer_facts`` stays what the other code of the workers asks (provider, source, id, name).
"""

import copy
import logging
from functools import partial
from typing import Any, Callable, Dict, Iterable, Set

try:
    from ...filtermate_core.domain.layer_facts import Reading
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.layer_facts import Reading

from .validation_utils import is_sip_deleted

logger = logging.getLogger('FilterMate.Infrastructure.LayerReading')

CALCULATED_READINGS = 8  # sources taken when a task is created for as many readings of calculated fields (_Sources)


class _ProviderReading:
    """What the task asks of the data provider."""

    def __init__(self, provider: Any):
        self._uri = provider.dataSourceUri()
        self._storage_type = provider.storageType()
        named = getattr(provider, 'geometryColumnName', None)  # QGIS 3.42 and later
        self._geometry_column = named() if named is not None else ''

    def dataSourceUri(self) -> str:
        return self._uri

    def storageType(self) -> str:
        return self._storage_type

    def geometryColumnName(self) -> str:
        return self._geometry_column


class LayerReading:
    """A layer of the project as it was when a task was created. Made on the main thread, read by the worker."""

    def __init__(self, layer: Any):
        """Read ``layer`` (main thread). No feature is read and no request is made here."""
        self._id, self._name = layer.id(), layer.name()
        self._provider_key, self._source = layer.providerType(), layer.source()
        self._valid = layer.isValid()
        self._crs = layer.crs()
        self._spatial = layer.isSpatial()
        self._is_vector = hasattr(layer, 'fields')
        if not self._is_vector:
            return
        self._geometry_type = layer.geometryType()
        self._subset = layer.subsetString()
        self._display_expression = layer.displayExpression()
        self._fields = layer.fields()
        self._key_indexes = list(layer.primaryKeyAttributes())
        self._related = self._related_layers()
        provider = layer.dataProvider()
        self._provider = _ProviderReading(provider) if provider is not None else None
        self._features = self._unsafe_fields = None
        if self._valid and provider is not None:
            self._open_features(layer, provider)

    def _open_features(self, layer: Any, provider: Any) -> None:
        """The source the worker reads features from, and the fields it must not ask it for."""
        if self._provider_key == 'virtual':
            return  # its query reads the layers of the project themselves, in the thread that asks
        if self._provider_key == 'memory' and self._subset:
            from ...adapters.qgis.main_thread_reads import looks_into
            if looks_into(self._subset, None):
                return  # so does its subset
        if layer.vectorJoins():
            # QgsVectorLayerFeatureSource would read every joined table here to fill their caches: the features of the
            # provider alone, without the joined and the virtual fields
            origin = getattr(type(self._fields), 'FieldOrigin', type(self._fields))
            from_provider = getattr(origin, 'OriginProvider', None)
            if from_provider is None:  # QGIS 3.38 and later
                from qgis.core import Qgis
                from_provider = Qgis.FieldOrigin.Provider
            self._unsafe_fields = {self._fields.at(index).name() for index in range(self._fields.count())
                                   if self._fields.fieldOrigin(index) != from_provider}
            self._features = with_its_variables(provider.featureSource(), layer)
            return
        from ...adapters.qgis.async_query import unsafe_virtual_fields
        self._unsafe_fields = unsafe_virtual_fields(layer)
        self._features = source_for_workers(layer)

    def release(self) -> None:
        """The task ended: let go of the files and connections of the feature source."""
        self._features = None

    def _related_layers(self) -> Dict[Any, bool]:
        """{(id, name) of a layer a ValueRelation field reads: whether the project has it}."""
        from .layer_utils import is_value_relation_layer_available, value_relation_target
        related = {}
        for index in range(self._fields.count()):
            setup = self._fields.at(index).editorWidgetSetup()
            if setup.type() == 'ValueRelation':
                target = value_relation_target(setup.config())
                if target not in related:
                    related[target] = is_value_relation_layer_available(*target)
        return related

    def id(self) -> str:
        return self._id

    def name(self) -> str:
        return self._name

    def providerType(self) -> str:
        return self._provider_key

    def source(self) -> str:
        return self._source

    def isValid(self) -> bool:
        return self._valid

    def crs(self) -> Any:
        return self._crs

    def sourceCrs(self) -> Any:
        return self._crs

    def isSpatial(self) -> bool:
        return self._spatial

    def geometryType(self) -> Any:
        return self._geometry_type

    def subsetString(self) -> str:
        return self._subset

    def displayExpression(self) -> str:
        return self._display_expression

    def fields(self) -> Any:
        return self._fields

    def primaryKeyAttributes(self) -> list:
        return self._key_indexes

    def editorWidgetSetup(self, index: int) -> Any:
        return self._fields.at(index).editorWidgetSetup()

    def dataProvider(self) -> Any:
        return self._provider

    def related_layer_available(self, layer_id: str, layer_name: str) -> bool:
        """Whether the project had the layer a ValueRelation field reads."""
        return self._related.get((layer_id, layer_name), False)

    def getFeatures(self, request: Any) -> Any:
        """The features, from the independent source of QGIS (any thread).

        Raises:
            RuntimeError: The layer has no features a worker may read (no provider, a virtual layer, a memory layer
                whose subset looks into another), or ``request`` asks for a field it cannot give (a virtual field whose
                expression reads the project, a joined one).
                The callers then do without the values.
        """
        if self._features is None:
            raise RuntimeError(f"Layer {self._name} has no feature source")
        from ...adapters.qgis.async_query import request_reads_fields
        if request_reads_fields(request, self._unsafe_fields, self._fields):
            raise RuntimeError(f"A field of {self._name} is not for a worker to read")
        return self._features.getFeatures(request)


class _MemoryProviderReading(_ProviderReading):
    def __init__(self, provider: Any):
        super().__init__(provider)
        self._spatial_index = provider.hasSpatialIndex()

    def hasSpatialIndex(self) -> Any:
        return self._spatial_index


class _Sources:
    """Sources of the same features of a layer, all made on the main thread.

    One is enough, but for the readings that evaluate its calculated fields: QGIS 4.3 and 4.4 give the variables of the
    project these are evaluated with to the first of them, and the next one from the same source crashes QGIS
    (QgsVectorLayerFeatureIterator::createExpressionContext). Each of these has its own.
    """

    def __init__(self, make: Callable, calculated: bool):
        """Make the sources (main thread).

        Args:
            make: Makes one.
            calculated: Whether the layer has calculated fields.
        """
        self._make = make
        self._made = [make() for _ in range(1 + (CALCULATED_READINGS if calculated else 0))]  # QGIS does not keep them
        self._unread = self._made[1:]

    def one(self, calculated: bool) -> Any:
        """A source to read, that evaluates the calculated fields or not."""
        if not calculated:
            return self._made[0]
        try:
            return self._unread.pop()
        except IndexError:
            from .layer_facts import on_main_thread
            self._made.append(on_main_thread(self._make))
            return self._made[-1]


class FeatureReading(LayerReading, Reading):
    """A layer of a filter whose features its worker may not read in the project, with its features (2026-12-28).

    A memory layer: the worker reads its features where the main thread changes them, when its edits are saved
    meanwhile. This is what the worker is given in its place (layer_facts.worker_layer). Or a layer that QGIS reads a
    memory layer for, one joined to it for instance: it stands for the features only (source_refusal.own_reading).

    The sources of features taken here show what the layer shows: its edits not saved yet, its joined and calculated
    fields, and the features selected in it. They share the features of the layer, and its spatial index, until one side
    changes: nothing is copied, 300,000 points or 3 take the same time. What an expression reads in another memory layer
    is left to the main thread (adapters/qgis/main_thread_reads.py).
    """

    def __init__(self, layer: Any, not_for_workers: Any = frozenset()):
        """Read ``layer`` (main thread).

        Args:
            layer: The layer.
            not_for_workers: The ids and names of the layers a worker may not read (layer_facts.not_for_workers).
        """
        self.layer = layer  # for finished(): nothing here calls it any more
        self._not_for_workers = not_for_workers
        self._selected, self._selected_count, self._count, self._extent = None, 0, None, None
        super().__init__(layer)

    def _open_features(self, layer: Any, provider: Any) -> None:
        from ...adapters.qgis.async_query import calculated_fields
        from ...adapters.qgis.main_thread_reads import read_on_main
        self._wkb_type, self._editable = layer.wkbType(), layer.isEditable()
        self._on_main, self._unsafe_fields = read_on_main(layer, self._not_for_workers)
        self._calculated = calculated_fields(layer)
        self._selected_count = layer.selectedFeatureCount()
        if self._selected_count:
            self._selected = _Sources(partial(_selected_source, layer), bool(self._calculated))
        self._features = self._whole = _Sources(partial(source_for_workers, layer), bool(self._calculated))
        if self._provider_key != 'memory':
            return
        self._provider = _MemoryProviderReading(provider)
        if not self._subset:
            self._count = layer.featureCount()  # else QGIS evaluates the subset on every feature
            return
        self._whole = _Sources(partial(_whole_source, layer), bool(self._calculated))

    def unfiltered(self) -> 'FeatureReading':
        """This memory layer without its subset, and without its selection."""
        whole = copy.copy(self)
        whole._features, whole._subset, whole._on_main = self._whole, '', False
        whole._selected, whole._selected_count, whole._count, whole._extent = None, 0, None, None
        return whole

    def to_layer(self, styled: bool = False) -> Any:
        """A memory layer with these features, that lives in the calling thread: for what QGIS itself reads a layer in
        (a reprojection, a buffer). The features have other ids.

        Args:
            styled: With the style and the metadata of the layer, read on the main thread now: to export it.

        Raises:
            ValueError: ``styled``, and a value not saved yet is one its field refuses.
        """
        from qgis.core import QgsField, QgsVectorLayer, QgsWkbTypes
        from qgis.PyQt.QtCore import QVariant
        features = list(self.getFeatures())
        options = QgsVectorLayer.LayerOptions()
        options.skipCrsValidation = True  # no question about an unknown one from a worker
        # Not made by QgsMemoryProviderUtils.createMemoryLayer(), nor its provider kept here: PyQt hears on the main
        # thread, later, that what QGIS made was deleted, and takes the next object at that address for it ("wrapped
        # C/C++ object of type QgsVectorLayer has been deleted", for the second layer of an export).
        layer = QgsVectorLayer(QgsWkbTypes.displayString(self._wkb_type), self._name, 'memory', options)
        layer.setCrs(self._crs)
        for number, field in enumerate(self._fields, start=1):
            layer.dataProvider().addAttributes([field])
            if layer.dataProvider().fields().count() < number:  # a type memory layers do not have: as text
                layer.dataProvider().addAttributes([QgsField(field.name(), QVariant.String, 'string')])
        layer.updateFields()
        provider = layer.dataProvider()
        if not provider.addFeatures(features)[0]:
            # QGIS stops at the first value not saved yet that its field refuses (a text too long): with this one, all
            # the features after it were missing, without a word.
            if styled:  # QGIS does not write it in a file either, and says so
                raise ValueError(f"{self._name}: {provider.lastError()}")
            layer.startEditing()
            layer.addFeatures(features[provider.featureCount():])  # not saved here either: QGIS reads them all the same
        layer.updateExtents()
        if styled:
            from .layer_facts import on_main_thread
            style, metadata = on_main_thread(self._look)
            layer.importNamedStyle(style)
            layer.setMetadata(metadata)
        return layer

    def _look(self) -> Any:
        from qgis.PyQt.QtXml import QDomDocument
        style = QDomDocument('qgis')
        self.layer.exportNamedStyle(style)
        return style, self.layer.metadata()

    def id(self) -> str:
        if is_sip_deleted(self.layer):  # as the layer itself: a target removed meanwhile is left out
            raise RuntimeError(f"Layer {self._name} was removed")
        return self._id

    def wkbType(self) -> Any:
        return self._wkb_type

    def isEditable(self) -> bool:
        return self._editable

    def hasSpatialIndex(self) -> Any:
        return self._provider.hasSpatialIndex()

    def getFeatures(self, request: Any = None) -> Any:
        """The features ``request`` asks for (a QgsFeatureRequest), all of them without one."""
        return self._read(self._features, request)

    def selectedFeatureCount(self) -> int:
        return self._selected_count

    def selectedFeatures(self) -> list:
        return list(self._read(self._selected)) if self._selected_count else []

    def selectedFeatureIds(self) -> list:
        """The ids of the features selected that the layer shows."""
        return [feature.id() for feature in self._read(self._selected, _bare_request())] if self._selected_count else []

    def featureCount(self) -> int:
        if self._count is None:
            self._count = sum(1 for _ in self.getFeatures(_bare_request()))
        return self._count

    def extent(self) -> Any:
        from qgis.core import QgsFeatureRequest, QgsRectangle
        if self._extent is None:
            extent = QgsRectangle()
            for feature in self.getFeatures(QgsFeatureRequest().setNoAttributes()):
                if feature.hasGeometry() and not feature.geometry().isEmpty():
                    extent.combineExtentWith(feature.geometry().boundingBox())
            self._extent = extent
        return QgsRectangle(self._extent)

    def _read(self, sources: Any, request: Any = None) -> Any:
        from qgis.core import QgsFeatureRequest
        from ...adapters.qgis.async_query import request_reads_fields
        from ...adapters.qgis.main_thread_reads import features_of, looks_into
        if sources is None:
            raise RuntimeError(f"Layer {self._name} has no feature source")
        if request is None:
            request = QgsFeatureRequest()
        expression = request.filterExpression()
        if expression is not None and looks_into(expression.expression(), self._not_for_workers, self._id):
            # Every field is read then
            return features_of(sources.one(bool(self._calculated)), request,
                               self._on_main or bool(self._unsafe_fields), expression_on_main=True)
        return features_of(sources.one(request_reads_fields(request, self._calculated, self._fields)), request,
                           self._on_main or request_reads_fields(request, self._unsafe_fields, self._fields))


def with_its_variables(source: Any, layer: Any) -> Any:
    """Main thread: ``source``, a source of the features of ``layer`` a worker reads.

    2026-12-30: a memory layer with a subset has it evaluated with the variables of the project, in every version of
    QGIS. Its source reads them for the first reading made of it, and keeps them: that one is made here, and left.
    """
    if layer.providerType() == 'memory' and layer.subsetString():
        source.getFeatures(_bare_request()).close()
    return source


def source_for_workers(layer: Any) -> Any:
    """Main thread: a source of the features of ``layer`` a worker reads."""
    from qgis.core import QgsVectorLayerFeatureSource
    return with_its_variables(QgsVectorLayerFeatureSource(layer), layer)


def _selected_source(layer: Any) -> Any:
    from qgis.core import QgsVectorLayerSelectedFeatureSource
    return with_its_variables(QgsVectorLayerSelectedFeatureSource(layer), layer)


def _whole_source(layer: Any) -> Any:
    """Main thread: a source of the features of a memory layer, without its subset."""
    from qgis.core import QgsVectorLayerFeatureSource
    provider, subset = layer.dataProvider(), layer.subsetString()
    silent = provider.blockSignals(True)  # nothing changes for the map
    try:
        provider.setSubsetString('')
        return QgsVectorLayerFeatureSource(layer)
    finally:
        provider.setSubsetString(subset)
        provider.blockSignals(silent)


def _bare_request() -> Any:
    """A request for the ids alone."""
    from qgis.core import QgsFeatureRequest
    return QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry).setNoAttributes()


def capture_layer_readings(layers: Iterable[Any], known: Iterable[str] = ()) -> Dict[str, LayerReading]:
    """Main thread: read the layers a task being created will register.

    Args:
        layers: Layers given to the task; what is not a layer, or is deleted, is left out.
        known: Ids of the layers already registered: the task passes them by.

    Returns:
        {layer id: its reading}. The task forgets them when it ends (they hold sources of features).
    """
    known_ids: Set[str] = set(known)
    readings: Dict[str, LayerReading] = {}
    for layer in layers:
        if isinstance(layer, str) or layer is None or is_sip_deleted(layer):
            continue
        try:
            layer_id = layer.id()
            if layer_id not in known_ids:
                readings[layer_id] = LayerReading(layer)
        except Exception as exc:  # one layer that cannot be read must not leave the others without their reading
            logger.warning(f"Layer not read before its registration: {exc}")
    return readings
