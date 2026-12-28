# -*- coding: utf-8 -*-
"""Objects of a class found on an orthophoto by FLAIR, for the agent and for automation.

``filtermate:detect_classes`` run in a background task while Qt serves events: QGIS stays usable and Stop ends it
between two tiles. The objects are added to the project as a layer of their own; no other layer changes.
"""
from __future__ import annotations

from ..agent import data_store

import logging
import math
import time
from typing import Any, Dict, Sequence

try:
    from ...filtermate_core.domain.layer_kind import LayerKind
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.layer_kind import LayerKind
from .drawn_objects import _layer_of_kind, _search_area
from .operations import layer_kind, running

logger = logging.getLogger('FilterMate.DetectedObjects')

# The most one call reads: a km2 took 76 to 158 s in QGIS for Windows, and the chat waits for it.
# filtermate:detect_classes takes more.
MAX_AREA_KM2 = 3.0
RUNTIME_MISSING = ("onnxruntime is not installed. The user installs it from the FilterMate dock: PIPETTE group of a raster, "
                   "Clicked object, then accept the installation. It cannot be installed from here: tell the user, and do "
                   "not call this again until they say it is done.")
# No path here: the folder of the profile holds the name of the user, and this goes to the model of the chat.
MODEL_MISSING = ("the FLAIR model is not installed, and FilterMate cannot download it yet. The Processing algorithm 'Find "
                 "the buildings, pools or other classes of an orthophoto (FLAIR)' says which file to put in which folder. "
                 "Tell the user, do not call this again until they say it is done, and offer what exists already: the buildings "
                 "of a national map (search_open_data) or of OpenStreetMap (add_osm_features).")
COLOURS = {
    'building': '232,89,12', 'greenhouse': '190,75,219', 'swimming_pool': '34,184,207', 'impervious_surface': '134,142,150',
    'pervious_surface': '173,181,189', 'bare_soil': '166,124,82', 'water': '28,126,214', 'snow': '116,192,252',
    'herbaceous_vegetation': '130,201,30', 'agricultural_land': '252,196,25', 'plowed_land': '176,137,104',
    'vineyard': '156,54,181', 'deciduous': '47,158,68', 'coniferous': '43,138,62', 'brushwood': '102,168,15',
}


def _outlines(layer: Any, names: Sequence[str]) -> None:
    """Outlined, the raster stays visible; one colour a class when there are several."""
    from qgis.core import QgsCategorizedSymbolRenderer, QgsFillSymbol, QgsRendererCategory

    def symbol(name: str) -> Any:
        return QgsFillSymbol.createSimple(
            {'color': '0,0,0,0', 'outline_color': f"{COLOURS.get(name, '232,89,12')},255", 'outline_width': '0.6'})
    if len(names) == 1:
        layer.renderer().setSymbol(symbol(names[0]))
        return
    layer.setRenderer(QgsCategorizedSymbolRenderer(
        'class', [QgsRendererCategory(name, symbol(name), name.replace('_', ' ')) for name in names]))


def detect_objects(raster: str, classes: Sequence[str], extent_wkt: str = '', extent_crs: str = '', min_area: float = 20.0,
                   name: str = '') -> Dict[str, Any]:
    """FLAIR finds the objects of ``classes`` on ``raster``, as a new polygon layer of the project.

    Args:
        raster: Raster layer id or name, an orthophoto of about 20 cm a pixel, drawn as on the map.
        classes: Names of ``flair_model.CLASSES``.
        extent_wkt: Area read, at most :data:`MAX_AREA_KM2`; the visible map by default.
        extent_crs: CRS of ``extent_wkt``; that of the raster by default.
        min_area: Least area of an object in square metres (the pools: 8 at most).
        name: Name of the layer added; by default the name of the raster followed by the classes.

    Returns:
        ``{layer, objects, by_class, area_km2, hidden_percent, failed_tiles, coarse_image, seconds}``. ``layer`` is None when nothing was
        found (none is added), ``by_class`` gives ``{count, area_m2}`` of each class asked.

    Raises:
        ValueError: A layer, a class or an area that does not fit, the model missing, stopped, or nothing could be read.
    """
    from qgis.core import QgsGeometry, QgsProcessingContext, QgsProject, QgsReferencedRectangle, QgsVectorLayer
    from ...processing.algorithms.class_detection_algorithm import DetectClassesAlgorithm
    from ..qgis.coverage_layers import class_detection, flair_model
    from ..qgis.coverage_layers.segmentation import area_measure
    from .map_coherence import note_added
    from .processing_tools import _feedback_class, _run
    from .project_control import _summary

    codes = flair_model.parse_classes(classes)
    if not codes:
        raise ValueError("give at least one class")
    least = float(min_area)
    if not math.isfinite(least) or least < 0:
        raise ValueError("min_area is a number of square metres, 0 or more")
    project = QgsProject.instance()
    image = _layer_of_kind(raster, LayerKind.RASTER)
    if image is None:
        raise ValueError(f"raster layer {raster!r} not found")
    if layer_kind(image) is not LayerKind.RASTER:
        raise ValueError(f"'{image.name()}' is not a raster layer")
    if not image.isValid():
        raise ValueError(f"'{image.name()}' is not available: its data source could not be opened")
    if image.crs().isValid() and image.crs().isGeographic():
        raise ValueError(f"'{image.name()}' is in degrees: reproject it in metres first (gdal:warpreproject)")
    missing = class_detection.missing_reason()
    if missing:
        raise ValueError(RUNTIME_MISSING if missing == 'runtime' else MODEL_MISSING)
    area = _search_area(image, extent_wkt, extent_crs, image.extent())
    square_km = (area_measure(image.crs())(QgsGeometry.fromRect(area)) or area.width() * area.height()) / 1e6
    if square_km > MAX_AREA_KM2:
        raise ValueError(f"the area is {square_km:.1f} km² and one call reads {MAX_AREA_KM2:.0f} km² at most: ask the user which "
                         "place is meant, zoom there or give its extent_wkt. The whole raster is read with the Processing "
                         "algorithm filtermate:detect_classes (16 km² at most, 1 to 3 minutes a km²)")

    image_id, image_name, crs = image.id(), image.name(), image.crs()
    names = [flair_model.CLASSES[code] for code in codes]
    algorithm = DetectClassesAlgorithm().create()
    context = QgsProcessingContext()
    context.setProject(project)
    feedback = _feedback_class()()
    # A file, as the outputs of run_algorithm: Redo of the turn opens it again.
    path = data_store.new_path("detected_objects.gpkg")
    begin = time.monotonic()
    with running("detect_objects"):
        ok, results = _run(algorithm, {
            algorithm.RASTER: image, algorithm.CLASSES: list(codes), algorithm.MIN_AREA: least,
            algorithm.EXTENT: QgsReferencedRectangle(area, crs), algorithm.OUTPUT: path}, context, feedback)
    if feedback.isCanceled():
        raise ValueError('stopped')
    if not ok:
        logger.warning("detect_objects on %s: %s", image_name, " | ".join(feedback.messages))
        raise ValueError(f"nothing could be read on '{image_name}' (the reason is in the FilterMate log)")
    if project.mapLayer(image_id) is None:  # the event loop ran: the user may have opened another project
        raise ValueError(f"'{image_name}' left the project while it was read: no layer was added")

    layer = QgsVectorLayer(data_store.vector_source(path), (name or '').strip()[:200]
                           or f"{image_name} ({', '.join(item.replace('_', ' ') for item in names)})"[:200], 'ogr')
    if not layer.isValid():
        raise ValueError(f"the objects found on '{image_name}' could not be opened again")
    by_class = {item: {'count': 0, 'area_m2': 0.0} for item in names}
    fields = layer.fields()
    kind, size = fields.lookupField('class'), fields.lookupField('area_m2')
    for feature in layer.getFeatures():
        row = by_class.get(str(feature.attribute(kind)))
        if row is not None:
            row['count'] += 1
            row['area_m2'] += float(feature.attribute(size) or 0.0)
    for row in by_class.values():
        row['area_m2'] = round(row['area_m2'], 1)
    total = sum(row['count'] for row in by_class.values())
    answer: Dict[str, Any] = {
        'layer': None, 'objects': total, 'by_class': by_class, 'area_km2': round(square_km, 3),
        'hidden_percent': round(float(results.get(algorithm.HIDDEN_PERCENT) or 0.0), 1),
        'failed_tiles': int(results.get(algorithm.FAILED_TILES) or 0),
        'coarse_image': bool(results.get(algorithm.COARSE_IMAGE)), 'seconds': round(time.monotonic() - begin, 1)}
    if total:
        try:
            _outlines(layer, names)
        except (AttributeError, RuntimeError) as exc:
            logger.debug(f"objects found left with their default style: {exc}")
        project.addMapLayer(layer)
        note_added(layer)
        answer['layer'] = _summary(layer)
    return answer
