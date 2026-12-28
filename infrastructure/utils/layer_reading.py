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

import logging
from typing import Any, Dict, Iterable, Set

from .validation_utils import is_sip_deleted

logger = logging.getLogger('FilterMate.Infrastructure.LayerReading')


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
            self._features = provider.featureSource()
            return
        from qgis.core import QgsVectorLayerFeatureSource
        from ...adapters.qgis.async_query import unsafe_virtual_fields
        self._unsafe_fields = unsafe_virtual_fields(layer)
        self._features = QgsVectorLayerFeatureSource(layer)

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
            RuntimeError: The layer has no features a worker may read (no provider, a virtual layer), or ``request``
                asks for a field it cannot give (a virtual field whose expression reads the project, a joined one).
                The callers then do without the values.
        """
        if self._features is None:
            raise RuntimeError(f"Layer {self._name} has no feature source")
        from ...adapters.qgis.async_query import request_reads_fields
        if request_reads_fields(request, self._unsafe_fields, self._fields):
            raise RuntimeError(f"A field of {self._name} is not for a worker to read")
        return self._features.getFeatures(request)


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
