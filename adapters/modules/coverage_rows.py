# -*- coding: utf-8 -*-
"""What a point cloud or a raster offers the widgets of a panel, the same questions to both: neither has a field nor a
feature (``cloud_rows``, ``raster_rows``)."""
from __future__ import annotations

from typing import Any, List, Tuple

from qgis.core import QgsFields

from ...core.modules.clicked_object import CLICKED_OBJECT
from ...core.modules.similar_objects import SIMILAR_OBJECTS
from ...core.modules.widget_types import CLOUD_KINDS, RANGE, VALUES, ZONE_VALUES
from . import cloud_rows, raster_rows


def is_coverage(layer: Any) -> bool:
    return cloud_rows.is_cloud(layer) or raster_rows.is_raster(layer)


def offered(layer: Any) -> bool:
    """Whether a widget can read ``layer``: every cloud; a raster whose values a panel filters, or an orthophoto."""
    return cloud_rows.is_cloud(layer) or raster_rows.is_raster(layer) and (
        not raster_rows.refusal(layer) or not raster_rows.refusal(layer, CLICKED_OBJECT))


def kinds(layer: Any) -> Tuple[str, ...]:
    """The widgets ``layer`` takes, the one that suits it last: the classes of a raster whose legend names them, else
    the figures of its values in a zone, and a range; the objects like the one clicked and the object clicked in an
    orthophoto (several bands)."""
    if raster_rows.is_raster(layer):
        if raster_rows.refusal(layer) and not raster_rows.refusal(layer, CLICKED_OBJECT):
            return (SIMILAR_OBJECTS, CLICKED_OBJECT)
        return (RANGE, VALUES) if raster_rows.classes(layer) else (ZONE_VALUES, RANGE)
    return CLOUD_KINDS


def names(layer: Any, kind: str = "") -> List[str]:
    return (raster_rows if raster_rows.is_raster(layer) else cloud_rows).names(layer, kind)


def fields(layer: Any, kind: str = "") -> QgsFields:
    return (raster_rows if raster_rows.is_raster(layer) else cloud_rows).fields(layer, kind)


def kind_for(layer: Any, name: str) -> str:
    """The widget that suits the attribute ``name`` of a cloud, or a raster."""
    return raster_rows.kind_for(layer) if raster_rows.is_raster(layer) else cloud_rows.kind_for(name)
