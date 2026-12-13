"""« Zoom to the result » of a panel: the map goes to the features its last spatial filter chose.

The choice rather than every feature the pass kept: the zone picked is where the operator works, and a target can
keep long features (a cable across ten zones) that would take the map far from it. FILTERING goes to its source
for the same reason (auto_zoom.zoom_layers_for_filter); as there, the buffer of the filter widens the extent.
"""
from qgis.core import QgsFeatureRequest, QgsRectangle
from qgis.utils import iface as default_iface

from ...core.modules.spatial import CUSTOM
from ..auto_zoom import _to_canvas_crs
from ..native_filter.choice import key_expression
from ..qgis.navigation import navigate_extent
from .store import layer_of


def choice_extent(row, layer):
    """The extent of the features ``row`` chooses in ``layer``, in the CRS of the layer, grown by its buffer.

    Args:
        row: A spatial filter of a panel.
        layer: Its source layer.

    Returns:
        The extent; None when the choice selects no feature with a geometry there.
    """
    if row.get("mode") == CUSTOM:
        expression = (row.get("expression") or "").strip()
    else:
        expression = key_expression(row.get("key"), row.get("chosen") or [], row.get("key_numeric", True))
    if not expression:
        return None
    extent = None
    request = QgsFeatureRequest().setFilterExpression(expression).setNoAttributes()
    for feature in layer.getFeatures(request):
        if not feature.hasGeometry():
            continue
        box = feature.geometry().boundingBox()
        if extent is None:
            extent = QgsRectangle(box)
        else:
            extent.combineExtentWith(box)
    if extent is None or extent.isNull():
        return None
    buffer = (row.get("settings") or {}).get("buffer_value") or 0
    if buffer > 0:
        extent.grow(buffer)
    return extent


def zoom_to_choice(row, project=None, iface_obj=None):
    """Move the map to the choice of ``row``, in the CRS of the map, with QGIS' margin around features.

    A null extent moves nothing; an extent without area (one point, points on a line) is centered at the scale the
    map has: there is nothing to zoom to.

    Returns:
        True when the map moved.
    """
    iface_obj = iface_obj or default_iface
    canvas = iface_obj.mapCanvas() if iface_obj is not None and hasattr(iface_obj, "mapCanvas") else None
    layer = layer_of(row, project)
    if canvas is None or layer is None:
        return False
    extent = choice_extent(row, layer)
    if extent is None:
        return False
    placed = _to_canvas_crs(extent, layer, canvas.mapSettings().destinationCrs())
    if placed is None or placed.isNull():
        return False
    if placed.isEmpty():
        canvas.setCenter(placed.center())
        canvas.refresh()
        return True
    navigate_extent(canvas, placed, feature_margin=True)
    return True
