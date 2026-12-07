# -*- coding: utf-8 -*-
"""
QGIS Vector Layer Adapter - Concrete Implementation of IVectorLayer

Wraps QgsVectorLayer to implement the abstract IVectorLayer interface
from filtermate_core.ports.qgis_port, enabling hexagonal architecture.

Author: FilterMate Team
Version: 4.1.0 (January 2026)
License: GNU GPL v2+
"""

from typing import Optional, List
from qgis.core import QgsVectorLayer, QgsWkbTypes
from qgis.PyQt.QtCore import QMetaType

try:
    from ...filtermate_core.ports.qgis_port import (
        IVectorLayer,
        GeometryType,
        FieldType,
        BoundingBox,
        CoordinateReferenceSystem
    )
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.ports.qgis_port import (
        IVectorLayer,
        GeometryType,
        FieldType,
        BoundingBox,
        CoordinateReferenceSystem
    )


class QGISVectorLayerAdapter(IVectorLayer):
    """
    Adapter wrapping QgsVectorLayer to implement IVectorLayer interface.

    This allows core domain logic to work with layers without
    directly depending on QGIS implementation.

    Example:
        >>> from qgis.core import QgsVectorLayer
        >>> qgs_layer = QgsVectorLayer("path/to/data.shp", "my_layer", "ogr")
        >>> adapter = QGISVectorLayerAdapter(qgs_layer)
        >>> adapter.feature_count()
        42
    """

    def __init__(self, qgs_layer: QgsVectorLayer):
        """
        Initialize adapter.

        Args:
            qgs_layer: QgsVectorLayer instance to wrap
        """
        if not isinstance(qgs_layer, QgsVectorLayer):
            raise TypeError(f"Expected QgsVectorLayer, got {type(qgs_layer)}")

        self._layer = qgs_layer

    @property
    def qgs_layer(self) -> QgsVectorLayer:
        """Get underlying QgsVectorLayer (for adapter-internal use)."""
        return self._layer

    def id(self) -> str:
        """Get unique layer identifier."""
        return self._layer.id()

    def name(self) -> str:
        """Get layer name."""
        return self._layer.name()

    def is_valid(self) -> bool:
        """Check if layer is valid and accessible."""
        return self._layer.isValid()

    def feature_count(self) -> int:
        """Get total number of features."""
        return self._layer.featureCount()

    def geometry_type(self) -> GeometryType:
        """Get layer geometry type."""
        wkb_type = self._layer.wkbType()

        # Map QgsWkbTypes to GeometryType enum
        type_map = {
            QgsWkbTypes.Type.Point: GeometryType.POINT,
            QgsWkbTypes.Type.LineString: GeometryType.LINE,
            QgsWkbTypes.Type.Polygon: GeometryType.POLYGON,
            QgsWkbTypes.Type.MultiPoint: GeometryType.MULTI_POINT,
            QgsWkbTypes.Type.MultiLineString: GeometryType.MULTI_LINE,
            QgsWkbTypes.Type.MultiPolygon: GeometryType.MULTI_POLYGON,
            QgsWkbTypes.Type.GeometryCollection: GeometryType.GEOMETRY_COLLECTION,
            QgsWkbTypes.Type.NoGeometry: GeometryType.NO_GEOMETRY,
        }

        flat_type = QgsWkbTypes.flatType(wkb_type)
        return type_map.get(flat_type, GeometryType.UNKNOWN)

    def crs(self) -> CoordinateReferenceSystem:
        """Get layer CRS."""
        qgs_crs = self._layer.crs()
        return CoordinateReferenceSystem(
            auth_id=qgs_crs.authid(),
            description=qgs_crs.description(),
            is_geographic=qgs_crs.isGeographic()
        )

    def extent(self) -> BoundingBox:
        """Get layer extent (bounding box)."""
        extent = self._layer.extent()
        return BoundingBox(
            xmin=extent.xMinimum(),
            ymin=extent.yMinimum(),
            xmax=extent.xMaximum(),
            ymax=extent.yMaximum()
        )

    def provider_type(self) -> str:
        """Get data provider type (postgres, spatialite, ogr, etc.)."""
        return self._layer.providerType()

    def source(self) -> str:
        """Get data source URI/path."""
        return self._layer.source()

    def field_names(self) -> List[str]:
        """Get list of field names."""
        return [field.name() for field in self._layer.fields()]

    def field_type(self, field_name: str) -> FieldType:
        """Get field data type."""
        fields = self._layer.fields()
        field_idx = fields.indexOf(field_name)

        if field_idx < 0:
            return FieldType.INVALID

        qvariant_type = fields.at(field_idx).type()

        # Map QMetaType (formerly QVariant) types to FieldType enum
        type_map = {
            QMetaType.Type.Int: FieldType.INT,
            QMetaType.Type.UInt: FieldType.UINT,
            QMetaType.Type.LongLong: FieldType.LONGLONG,
            QMetaType.Type.ULongLong: FieldType.ULONGLONG,
            QMetaType.Type.Double: FieldType.DOUBLE,
            QMetaType.Type.QString: FieldType.STRING,
            QMetaType.Type.QDate: FieldType.DATE,
            QMetaType.Type.QTime: FieldType.TIME,
            QMetaType.Type.QDateTime: FieldType.DATETIME,
            QMetaType.Type.Bool: FieldType.BOOL,
            QMetaType.Type.QByteArray: FieldType.BLOB,
        }

        return type_map.get(qvariant_type, FieldType.INVALID)

    def primary_key_field(self) -> Optional[str]:
        """
        Get primary key field name if exists.

        Returns:
            Primary key field name, or None if no PK defined
        """
        # Try to get primary key from data provider
        data_provider = self._layer.dataProvider()
        if data_provider:
            pk_indexes = data_provider.pkAttributeIndexes()
            if pk_indexes and len(pk_indexes) > 0:
                fields = self._layer.fields()
                pk_idx = pk_indexes[0]  # Take first PK if composite
                if pk_idx >= 0 and pk_idx < fields.count():
                    return fields.at(pk_idx).name()

        # Fallback: look for common PK field names
        field_names_lower = [f.lower() for f in self.field_names()]
        for common_pk in ['id', 'fid', 'pk', 'objectid', 'gid']:
            if common_pk in field_names_lower:
                idx = field_names_lower.index(common_pk)
                return self.field_names()[idx]

        return None

    def subset_string(self) -> str:
        """Get current subset filter expression."""
        return self._layer.subsetString()

    def set_subset_string(self, expression: str) -> bool:
        """
        Set subset filter expression.

        Args:
            expression: Filter expression (QGIS expression syntax)

        Returns:
            bool: True if successful
        """
        return self._layer.setSubsetString(expression)

    def reload(self) -> None:
        """Reload layer data."""
        self._layer.reload()

    def __repr__(self) -> str:
        """String representation for debugging."""
        return (
            "QGISVectorLayerAdapter("
            f"name='{self.name()}', "
            f"provider='{self.provider_type()}', "
            f"features={self.feature_count()}, "
            f"geom_type={self.geometry_type().name})"
        )

    def __eq__(self, other) -> bool:
        """Equality comparison based on layer ID."""
        if not isinstance(other, QGISVectorLayerAdapter):
            return False
        return self.id() == other.id()
