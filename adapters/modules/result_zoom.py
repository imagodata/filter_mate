"""« Follow the choice » of a panel: the map goes to the features its last spatial filter chose.

The choice rather than every feature the pass kept: the zone picked is where the operator works, and a target can
keep long features (a cable across ten zones) that would take the map far from it. FILTERING goes to its source
for the same reason (auto_zoom.zoom_layers_for_filter); as there, the buffer of the filter widens the extent, in
metres as the pass reads it.
"""
from qgis.core import (
    QgsCoordinateTransform, QgsExpression, QgsExpressionContext, QgsExpressionContextUtils, QgsFeatureRequest,
    QgsGeometry, QgsProject, QgsRectangle,
)
from qgis.utils import iface as default_iface

from ...core.geometry.crs_utils import metric_crs_for
from ...core.modules.spatial import CUSTOM
from ..native_filter.choice import key_expression
from ..qgis.navigation import navigate_extent
from .store import layer_of


def _metres(value):
    """A buffer as the pass reads it: a number of metres; nothing for NULL, a text or a negative one (the pass shrinks
    the choice: its extent is enough)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    return float(value) if value > 0 else 0.0


def choice_expression(row):
    """The QGIS expression of the features a spatial filter chooses in its source; "" when it chooses none."""
    if row.get("mode") == CUSTOM:
        return (row.get("expression") or "").strip()
    return key_expression(row.get("key"), row.get("chosen") or [], row.get("key_numeric", True)) or ""


def choice_extent(row, layer, project=None):
    """The extent of the features ``row`` chooses in ``layer``, grown by its buffer as the pass grows them.

    The buffer is in metres: the pass reads it in the CRS of the source when it is in metres, else in the metric CRS
    it chooses for the source (a UTM zone: ``crs_utils.metric_crs_for``, given the same features), where the extent is
    grown too. A buffer by expression is read for each feature chosen.

    Args:
        row: A spatial filter of a panel.
        layer: Its source layer.
        project: The project of its transforms; the current one when not given.

    Returns:
        ``(extent, crs)``: the extent and the CRS it is in; None when the choice selects no feature with a
        geometry there.
    """
    expression = choice_expression(row)
    if not expression:
        return None
    project = project if project is not None else QgsProject.instance()
    settings = row.get("settings") or {}
    by_expression = (settings.get("buffer_value_expression") or "").strip()
    value = _metres(settings.get("buffer_value") or 0)
    request = QgsFeatureRequest().setFilterExpression(expression)
    buffer, context = None, None
    if by_expression:
        buffer = QgsExpression(by_expression)
        context = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(layer))
        buffer.prepare(context)
        request.setSubsetOfAttributes(buffer.referencedColumns(), layer.fields())
    else:
        request.setNoAttributes()
    chosen = []
    for feature in layer.getFeatures(request):
        if not feature.hasGeometry():
            continue
        if buffer is not None:
            context.setFeature(feature)
            chosen.append((feature.geometry(), _metres(buffer.evaluate(context))))
        else:
            chosen.append((feature.geometry(), value))
    crs, to_metric = layer.crs(), None
    if by_expression or value:
        metric = metric_crs_for(crs, layer, [shape for shape, _grow in chosen], 1.0 if by_expression else value)
        if metric is not None:
            to_metric, crs = QgsCoordinateTransform(crs, metric, project.transformContext()), metric
    extent = None
    for shape, grow in chosen:
        box = QgsRectangle(shape.boundingBox())
        if to_metric is not None:
            box = to_metric.transformBoundingBox(box)
        if grow:
            box.grow(grow)
        if extent is None:
            extent = box
        else:
            extent.combineExtentWith(box)
    if extent is None or extent.isNull():
        return None
    return extent, crs


def _placed(extent, crs, canvas_crs, project):
    """``extent`` in the CRS of the map; None when it cannot be placed there."""
    if canvas_crs is None or not canvas_crs.isValid() or crs == canvas_crs:
        return extent
    try:
        return QgsCoordinateTransform(crs, canvas_crs, project.transformContext()).transformBoundingBox(extent)
    except Exception:  # QgsCsException: out of the domain of the map's CRS
        return None


def zoom_to_layers(layers, selected, project=None, iface_obj=None):
    """Move the map to the features of ``layers`` together: those selected, or all those their filter leaves.

    Returns:
        True when the map moved.
    """
    from ..auto_zoom import _layer_extent
    iface_obj = iface_obj or default_iface
    canvas = iface_obj.mapCanvas() if iface_obj is not None and hasattr(iface_obj, "mapCanvas") else None
    if canvas is None:
        return False
    project = project if project is not None else QgsProject.instance()
    whole = None
    for layer in layers:
        box = layer.boundingBoxOfSelected() if selected else _layer_extent(layer)
        if box is None or box.isNull():
            continue
        placed = _placed(QgsRectangle(box), layer.crs(), canvas.mapSettings().destinationCrs(), project)
        if placed is None or placed.isNull():
            continue
        if whole is None:
            whole = QgsRectangle(placed)
        else:
            whole.combineExtentWith(placed)
    if whole is not None and whole.isEmpty():
        whole.grow(max(whole.width(), whole.height()) / 20)  # points on a line: a width, no height, to zoom to
    return _go_to(canvas, whole)


def zoom_to_zones(zones, project=None, iface_obj=None):
    """Move the map to the zones drawn for rasters together: ``(polygon in WKT, its CRS)`` each.

    Returns:
        True when the map moved.
    """
    iface_obj = iface_obj or default_iface
    canvas = iface_obj.mapCanvas() if iface_obj is not None and hasattr(iface_obj, "mapCanvas") else None
    if canvas is None:
        return False
    project = project if project is not None else QgsProject.instance()
    whole = None
    for wkt, crs in zones:
        placed = _placed(QgsGeometry.fromWkt(wkt).boundingBox(), crs, canvas.mapSettings().destinationCrs(), project)
        if placed is None or placed.isNull():
            continue
        if whole is None:
            whole = QgsRectangle(placed)
        else:
            whole.combineExtentWith(placed)
    return _go_to(canvas, whole)


def _go_to(canvas, placed):
    if placed is None or placed.isNull():
        return False
    if placed.isEmpty():
        canvas.setCenter(placed.center())
        canvas.refresh()
        return True
    navigate_extent(canvas, placed, feature_margin=True)
    return True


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
    project = project if project is not None else QgsProject.instance()
    found = choice_extent(row, layer, project)
    if found is None:
        return False
    return _go_to(canvas, _placed(*found, canvas.mapSettings().destinationCrs(), project))
