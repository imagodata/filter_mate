# -*- coding: utf-8 -*-
"""Driving QGIS beyond filters: the view, the selection, the layer tree, layers added or removed, open data.

Main thread only, plain dicts out. Nothing here undoes itself: the chat captures the selections, the
visibility and the layers added or removed before each call (``adapters/agent/turn_effects.py``) and brings
them back with the turn; a zoom is not undone, and a memory layer removed is gone (the chat asks first).
"""
from __future__ import annotations

import json
import logging
import os
import re
import zipfile
from contextlib import contextmanager
import math
from typing import Any, Callable, Dict, List, Optional, Tuple

from ...core.agent.basemaps import (
    DEFAULT_ZMAX, access_problem, default_title, is_image, known, sample_tiles, template_problem, xyz_uri,
)
from ...core.agent.open_data import (
    FILE_CATALOGUE_KINDS, KIND_CKAN, KIND_DATAGOUV, KIND_GEOCODER, KIND_STAC, KIND_WFS, KIND_WMS, KIND_WMTS, KIND_XYZ,
    RemoteFile, archive_member,
    extent_note, extent_relation, follow_redirects, gdal_source, global_bounds, is_point_cloud, is_web_page,
    megabytes, geocode_url, parse_places,
    parse_results, parse_stac_items, reads_in_place, remote_file, resolve_platform, resolved_problem, search_url,
    source_problem, stac_coverage_rank, stac_search_body, valid_day,
)
from ...core.agent.sql_guard import expression_problem, quoted_identifiers
from ...core.agent.style_presets import scale_words
try:
    from ...filtermate_core.domain.layer_kind import LayerKind
    from ...filtermate_core.filter.expression_combiner import closable
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.layer_kind import LayerKind
    from filtermate_core.filter.expression_combiner import closable
from ..agent.bounded_http import STOPPED, TOO_LARGE, TOO_LONG, HttpFailure, fetch
from ..agent import data_store, source_metadata
from ..qgis.feature_count import exact_feature_count
from ..qgis.result_notes import result_note
from . import map_coherence
from .operations import layer_kind, resolve_layer

logger = logging.getLogger('FilterMate.ProjectControl')

MAX_COORDINATE = 1e9
MAX_PAYLOAD = 5 * 1024 * 1024
# 2026-11-14: data.gouv.fr answered the same search in 1 s, in 33 s or not at all, and once with a page that was not
# JSON. A search is asked twice before it fails, a short wait first: a platform that only stalled answers the second.
SEARCH_TIMEOUTS_MS = (20_000, 45_000)
_OVERLOADED = (502, 503, 504)
BASEMAP_TIMEOUT_MS = 15_000
_ELSEWHERE = ". It was asked twice: search another platform of the list rather than this one again."
# A whole-file download is bounded in size and in time.
MAX_DOWNLOAD = 512 * 1024 * 1024
DOWNLOAD_TIMEOUT_MS = 180_000
MAX_UNZIPPED = 4 * MAX_DOWNLOAD
_SMALLER = "look for a smaller extract of it (a region, a department) or for the same data as a service layer"


def _iface():
    try:
        from qgis.utils import iface
    except ImportError:
        return None
    return iface


def _canvas():
    iface = _iface()
    canvas = iface.mapCanvas() if iface is not None else None
    if canvas is None:
        raise ValueError("QGIS has no map canvas here (no window)")
    return canvas


def _summary(layer, count_features: bool = True) -> Dict[str, Any]:
    crs = layer.crs()
    # On a web service the count is one more request, blocking and out of reach of Stop.
    count = exact_feature_count(layer) if count_features and hasattr(layer, 'featureCount') else -1
    why = result_note(layer) if hasattr(layer, 'subsetString') else ''
    return {'layer_id': layer.id(), 'name': layer.name(), 'layer_kind': layer_kind(layer).value,
            'provider_type': layer.providerType(), 'crs_authid': crs.authid() if crs is not None else '',
            'feature_count': count if isinstance(count, int) else -1, **({'approximate': why} if why else {})}


def _arranged(answer: Dict[str, Any], words: str) -> Dict[str, Any]:
    """``answer`` with what the common rule did to the layer it tells about (map_coherence.settle), when it did any."""
    if words:
        answer['arranged'] = words
    return answer


def _with_replacement_source(answer, source):
    if source.get("catalogue_fallback"):
        from ..agent.processing_trace import report_sources

        answer["replacement_source"] = report_sources([source])[0]
    return answer


NO_LAYER = ("the map has no layer, so nothing was zoomed: QGIS draws nothing on it, and the first layer added moves the "
            "map to that layer and gives it its CRS")


def map_has_layer() -> bool:
    """Whether the layer tree holds a layer QGIS can place on the map: valid, with geometries or pixels.

    Without one, QGIS draws nothing, and the first layer that comes gives the map its CRS and its extent a turn of the
    event loop later: a zoom made before is lost (QGIS 3.22, 3.44 and 4.2, 2026-11-29). An unchecked layer counts:
    the map keeps a zoom then.
    """
    from qgis.core import QgsProject
    for node in QgsProject.instance().layerTreeRoot().findLayers():
        layer = node.layer()
        try:
            if layer is not None and layer.isValid() and layer.isSpatial():
                return True
        except RuntimeError:  # a layer being deleted
            continue
    return False


def _settle_canvas() -> None:
    """Give the map now what QGIS gives it at the next turn of the event loop: the layers of the tree and, for the
    first layer of an empty project, its CRS and its extent. A zoom right after that layer came was undone a moment
    later, or its transition cut short (2026-11-29)."""
    try:
        bridge = _iface().layerTreeCanvasBridge()
        if bridge is not None:
            bridge.setCanvasLayers()
    except (AttributeError, RuntimeError, TypeError):  # no window, or a host whose map follows the tree itself
        pass


def project_is_empty() -> bool:
    """Whether the project holds no layer at all (the only case where a chat zoom adds a basemap first)."""
    from qgis.core import QgsProject
    return not QgsProject.instance().mapLayers()


def blank_map_problem() -> str:
    """Why the map would show nothing, "" when a layer can be drawn: no layer at all (``NO_LAYER``), or layers that
    cannot be opened, have no geometry or are out of the layer tree, named (2026-11-30, review of #672)."""
    if map_has_layer():
        return ""
    from qgis.core import QgsProject
    broken, tables, outside = [], [], []
    for layer in QgsProject.instance().mapLayers().values():
        try:
            name = layer.name()
            (broken if not layer.isValid() else tables if not layer.isSpatial() else outside).append(name)
        except RuntimeError:  # a layer being deleted
            continue
    if not (broken or tables or outside):
        return NO_LAYER

    def named(names):
        return ", ".join(repr(name) for name in names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
    parts = ([f"{named(broken)} cannot be opened (missing or unreadable source)"] if broken else []) \
        + ([f"{named(tables)} have no geometry"] if tables else []) \
        + ([f"{named(outside)} are not in the layer tree"] if outside else [])
    return ("no layer of the project can be drawn, so nothing was zoomed: " + "; ".join(parts)
            + ". Repair their source, or add a layer with geometries or pixels")


def _asked_extent(extent_wkt: str, crs: Optional[str], default):
    """The bounding box of ``extent_wkt`` and the CRS it is in: ``crs``, else ``default``."""
    from qgis.core import QgsCoordinateReferenceSystem
    from .work_area import wkt_geometry
    geometry = wkt_geometry(extent_wkt)
    if geometry.isNull() or geometry.isEmpty():
        raise ValueError("the WKT could not be read")
    source = QgsCoordinateReferenceSystem(crs) if crs else default
    if crs and not source.isValid():
        raise ValueError(f"unknown CRS {crs!r}")
    return geometry.boundingBox(), source


def zoom_problem(extent_wkt: Optional[str] = None, crs: Optional[str] = None) -> str:
    """What zoom_to would refuse in its arguments alone (a WKT or a CRS it cannot read), "" when none: checked before
    a basemap is added for it."""
    if not extent_wkt:
        return ""
    try:
        _asked_extent(extent_wkt, crs, None)
    except ValueError as exc:
        return str(exc)
    return ""


def map_crs() -> str:
    """The authid of the CRS of the map, "" without a map or an authid."""
    try:
        return _canvas().mapSettings().destinationCrs().authid()
    except (ValueError, AttributeError, RuntimeError):
        return ""


def zoom_to(layer: Optional[str] = None, extent_wkt: Optional[str] = None, crs: Optional[str] = None,
            selected_only: bool = False) -> Dict[str, Any]:
    """Zoom the map to a layer, its selection, or an extent given as WKT; None of them = the full extent.

    An extent given without ``crs`` is in the CRS the map has when the call comes: the first layer of an empty
    project may change it before the zoom (a basemap: Web Mercator), the degrees asked are not read as metres then.

    Raises:
        ValueError: No map here, an argument it cannot read, a layer that is not there or has nothing to show, or a
            map on which nothing can be drawn (``blank_map_problem``: nothing would show, and the first layer added
            would move the map).
    """
    from qgis.core import QgsCoordinateTransform, QgsCsException, QgsProject
    canvas = _canvas()
    asked_in = canvas.mapSettings().destinationCrs()
    _settle_canvas()  # before the CRS of the map is read: a first layer just added changes it
    project = QgsProject.instance()
    target = canvas.mapSettings().destinationCrs()
    if extent_wkt:
        rect, source = _asked_extent(extent_wkt, crs, asked_in)
        problem = blank_map_problem()
        if problem:
            raise ValueError(problem)
        if source.isValid() and target.isValid() and source != target:
            try:
                rect = QgsCoordinateTransform(source, target, project).transformBoundingBox(rect)
            except QgsCsException:
                raise ValueError("this area cannot be shown in the CRS of the map") from None
    elif layer:
        found = resolve_layer(layer)
        if found is None:
            raise ValueError(f"layer {layer!r} not found")
        if selected_only:
            if layer_kind(found) is not LayerKind.VECTOR or not found.selectedFeatureCount():
                raise ValueError(f"'{found.name()}' has no selected feature")
            rect = found.boundingBoxOfSelected()
            if found.selectedFeatureCount() == 1:
                # QGIS expands a selection consisting of POINT(0 0) to [-1, 1].
                # Keep the real geometry and let the shared pixel margin handle points.
                feature = next(found.getSelectedFeatures(), None)
                if feature is not None and feature.hasGeometry():
                    rect = feature.geometry().boundingBox()
        else:
            rect = found.extent()
        if rect.isNull() and not selected_only:
            raise ValueError(f"'{found.name()}' has nothing to zoom to")
        problem = blank_map_problem()
        if problem:
            raise ValueError(problem)
        try:
            rect = QgsCoordinateTransform(found.crs(), target, project).transformBoundingBox(rect)
        except QgsCsException:
            raise ValueError(f"'{found.name()}' cannot be shown in the CRS of the map") from None
    else:
        problem = blank_map_problem()
        if problem:
            raise ValueError(problem)
        canvas.zoomToFullExtent()
        return {'extent_wkt': canvas.extent().asWktPolygon(), 'scale': canvas.scale()}
    coordinates = (rect.xMinimum(), rect.xMaximum(), rect.yMinimum(), rect.yMaximum())
    if not all(math.isfinite(value) and abs(value) <= MAX_COORDINATE for value in coordinates):
        raise ValueError("this area is out of range")
    if rect.isEmpty():
        from ..auto_zoom import _grow_degenerate
        rect = _grow_degenerate(rect, canvas)
    from ..qgis.navigation import navigate_extent
    completed = navigate_extent(canvas, rect, wait=True)
    answer = {'extent_wkt': canvas.extent().asWktPolygon(), 'scale': canvas.scale()}
    if not completed:
        answer['interrupted'] = True
    return answer


SHOWN_SHARE = 0.1
"""The least share of the map a place covers, inside it, for the map to be said to show it already."""


def show_place(area: Any = None, extent_wkt: str = '', crs: str = '') -> str:
    """Zoom the map on the place a layer was just added for, when the map does not show it yet, so that the user sees
    the layers that follow come in (2026-12-01). Returns the words of the place zoomed on; '' when nothing was zoomed.

    A place is what the call named (``area``: a WKT, a box or a layer; ``extent_wkt``) or the area the user chose in the
    panel: never the cascade (the data of the project, the map), which the map shows already. A map that already shows
    the place (inside it, covering at least ``SHOWN_SHARE`` of it) is not moved: the second layer of a place, or a place
    the model or the user zoomed on.
    """
    from ...core.agent import work_area as rules
    from .work_area import choice, resolve
    kind = rules.parse_area(area)[0]
    if kind == 'word' or (kind == 'empty' and not (extent_wkt or '').strip() and not choice()):
        return ''
    try:
        zone = resolve(area=area, extent_wkt=extent_wkt, crs=crs)
    except ValueError:
        return ''
    if zone.kind != rules.GIVEN:
        return ''
    canvas = _canvas()
    _settle_canvas()  # the CRS and the extent the first layer of an empty project gives the map, before they are read
    if blank_map_problem():
        return ''
    try:
        rect = zone.rect_in(canvas.mapSettings().destinationCrs())
    except ValueError:  # a point, a line, or a place the CRS of the map cannot hold
        return ''
    coordinates = (rect.xMinimum(), rect.xMaximum(), rect.yMinimum(), rect.yMaximum())
    if not all(math.isfinite(value) and abs(value) <= MAX_COORDINATE for value in coordinates) or rect.isEmpty():
        return ''
    view = canvas.extent()
    if view.contains(rect) and rect.width() * rect.height() >= SHOWN_SHARE * view.width() * view.height():
        return ''
    from ..qgis.navigation import navigate_extent
    navigate_extent(canvas, rect, wait=True)
    return zone.words


_GRID_ADDRESS = re.compile(r'(?:://|/vsi[a-z]*[/\\]|\\)', re.IGNORECASE)
"""A CRS definition reaching the network (an address, /vsicurl/...) or a shared drive (a UNC path)."""
_GRID_FILE = re.compile(r'\+[a-z_]*(?:nadgrids|geoidgrids|grids?)\s*=\s*[^,\s]*[/\\]', re.IGNORECASE)
"""A grid named by its file in a PROJ definition (+nadgrids=/..., +geoidgrids=C:\\...)."""
_GRID_QUOTED = re.compile(r'parameterfile\s*\[\s*"[^"]*(?:[/\\]|://)', re.IGNORECASE)
"""A grid named by its file or address in WKT (PARAMETERFILE["/..."], PARAMETERFILE["https://..."])."""


def crs_definition(crs) -> str:
    """What brings ``crs`` back: its authid, or ``WKT:`` and its WKT for a CRS of its own."""
    return crs.authid() or ('WKT:' + crs.toWkt()) if crs.isValid() else ''


def crs_from_definition(definition: str):
    from qgis.core import QgsCoordinateReferenceSystem
    if definition.startswith('WKT:'):
        return QgsCoordinateReferenceSystem.fromWkt(definition[4:])
    return QgsCoordinateReferenceSystem(definition)


def set_project_crs(crs: str) -> Dict[str, Any]:
    """Set the CRS of the project, which the map follows: layers in other CRS are reprojected on the fly.

    ``crs`` is an authid (EPSG:2154), an EPSG code alone (2154), a ``PROJ:`` string (suggest_crs makes some), or a
    layer of the project whose CRS is taken.

    Raises:
        ValueError: A CRS QGIS does not know, a layer with none, or a definition naming a grid by its address or
            its file (give an authid, which downloads nothing and reads no file).
    """
    from qgis.core import QgsCoordinateReferenceSystem, QgsProject, QgsUnitTypes
    text = str(crs or '').strip()
    if not text:
        raise ValueError('give a CRS, such as EPSG:2154')
    layer = resolve_layer(text)
    if layer is not None:
        target = layer.crs()
    else:
        if _GRID_ADDRESS.search(text) or _GRID_FILE.search(text) or _GRID_QUOTED.search(text):
            # A PROJ or WKT definition can name a grid by its address (/vsicurl/https://...) or its file
            # (+nadgrids=/..., PARAMETERFILE["/..."]): QGIS would download or read it at the first transform,
            # without asking (audit of 2026-11-24). An authid needs neither. A bare "= /" outside a grid
            # parameter is descriptive text, not a grid (2026-11-26).
            raise ValueError(f"{text[:60]!r} names a grid by its address or its file: give an authid such as "
                             "EPSG:2154 (Lambert-93) or EPSG:4326 (WGS 84), or a layer of the project")
        target = QgsCoordinateReferenceSystem(f"EPSG:{text}" if text.isdigit() else text)
    if not target.isValid():
        raise ValueError(f"{text!r} is no CRS QGIS knows: give an authid such as EPSG:2154 (Lambert-93) or "
                         "EPSG:4326 (WGS 84), or a layer of the project")
    project = QgsProject.instance()
    previous = project.crs()
    project.setCrs(target)
    units = QgsUnitTypes.toString(target.mapUnits())
    # A CRS of its own (a PROJ: string suggest_crs made) has no authid: echo what was asked, never ''.
    named = target.authid() or target.description() or (text if len(text) <= 80 else text[:80] + '…')
    return {'crs': named, 'description': target.description(),
            'units': units, 'geographic': bool(target.isGeographic()),
            'previous': previous.authid() or previous.description() if previous.isValid() else '',
            'note': 'The map follows the CRS of the project; layers in other CRS are reprojected on the fly.'}


MAX_FEATURES_READ = 20_000  # per layer, for the longitudes of its features; beyond, its extent


def _spans_antimeridian(box) -> bool:
    """Whether the box in degrees touches both -180 and 180: only then are the parts read one by one (a
    multipart across the antimeridian spans the whole circle: Fiji)."""
    try:
        return box.xMinimum() <= -179.0 and box.xMaximum() >= 179.0
    except (RuntimeError, AttributeError):
        return True


def _is_backdrop(layer) -> bool:
    """A rendered backdrop (XYZ tiles, WMS/WMTS, vector tiles): its world-wide extent must not place the data
    (audit of 2026-11-24: a visible XYZ base gave the world, and a layer at Toulouse was offered Robinson)."""
    try:
        provider = (layer.providerType() or "").lower()
    except (RuntimeError, AttributeError):
        return False
    if provider in ("wms", "wmts", "vectortile", "xyz", "arcgismapserver"):
        return True
    try:
        source = layer.source() or ""
    except (RuntimeError, AttributeError):
        return False
    return "type=xyz" in source.lower()


def longitude_span(intervals: List[Tuple[float, float]]) -> Tuple[float, float]:
    """West and east of longitude intervals (-180..180, west <= east each) on the circle: the complement of the
    largest gap between them; west > east when the data cross the antimeridian (Fiji, the Pacific)."""
    merged: List[List[float]] = []
    for west, east in sorted(intervals):
        if merged and west <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], east)
        else:
            merged.append([west, east])
    if not merged:
        raise ValueError('no extent')
    # The gap across the antimeridian, then those between the intervals: the largest is where the data are not.
    best_gap, west, east = merged[0][0] + 360.0 - merged[-1][1], merged[0][0], merged[-1][1]
    for before, after in zip(merged, merged[1:]):
        gap = after[0] - before[1]
        if gap > best_gap:
            best_gap, west, east = gap, after[0], before[1]
    return west, east


def _bounds_in_degrees(layers: Optional[List[str]] = None) -> Tuple[List[float], str]:
    """``[west, south, east, north]`` in WGS 84 of ``layers`` (default: the layers shown, then the map view) and
    what they come from; west > east when the data cross the antimeridian (2026-11-22, review: Fiji got the world)."""
    from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeatureRequest, QgsProject,
                           QgsVectorLayer)
    project = QgsProject.instance()
    wgs84 = QgsCoordinateReferenceSystem('EPSG:4326')
    chosen = []
    for reference in layers or []:
        layer = resolve_layer(reference)
        if layer is None:
            raise ValueError(f"layer {reference!r} not found")
        if not layer.crs().isValid():
            raise ValueError(f"'{layer.name()}' has no known source CRS; identify it before choosing a projection")
        chosen.append(layer)
    origin = 'layers'
    if not chosen:
        shown = [node.layer() for node in project.layerTreeRoot().findLayers()
                 if node.isVisible() and node.layer() is not None and node.layer().crs().isValid()]
        data = [layer for layer in shown if not _is_backdrop(layer)]
        chosen = data or shown  # backdrops alone: their extent is all there is, as the map view would give
        origin = 'layers shown'
    intervals: List[Tuple[float, float]] = []
    south, north = 90.0, -90.0

    def add(box) -> None:
        nonlocal south, north
        if box.isNull() or not all(math.isfinite(value) for value in (box.xMinimum(), box.xMaximum(),
                                                                       box.yMinimum(), box.yMaximum())):
            return
        intervals.append((max(-180.0, box.xMinimum()), min(180.0, box.xMaximum())))
        south, north = min(south, box.yMinimum()), max(north, box.yMaximum())

    for layer in chosen:
        if layer.extent().isNull() or not layer.crs().isValid():
            continue
        try:
            transform = QgsCoordinateTransform(layer.crs(), wgs84, project)
            box = transform.transformBoundingBox(layer.extent())
            subset, count = "", -1
            if isinstance(layer, QgsVectorLayer):
                try:
                    layer.updateExtents()
                    box = transform.transformBoundingBox(layer.extent())
                    subset = layer.subsetString() or ""
                    count = layer.featureCount()
                except (RuntimeError, AttributeError):
                    pass
            if isinstance(layer, QgsVectorLayer) and 0 <= count <= MAX_FEATURES_READ and (
                    subset or _spans_antimeridian(box)):
                # The span of the features kept with a filter, and part by part across the antimeridian.
                # Otherwise the extent does: reading 20,000 features cost 4.8 s a layer (audit of 2026-11-24).
                request = QgsFeatureRequest().setNoAttributes().setLimit(MAX_FEATURES_READ)
                for feature in layer.getFeatures(request):
                    if feature.hasGeometry():
                        for part in feature.geometry().constParts():
                            add(transform.transformBoundingBox(part.boundingBox()))
            else:
                add(box)
        except Exception:  # nosec B112 - a layer or a feature that cannot be transformed counts for nothing
            continue
    if not intervals:  # nothing with an extent: the view
        try:
            from qgis.utils import iface
            canvas = iface.mapCanvas() if iface is not None else None
        except Exception:  # nosec B110 - no interface (a script)
            canvas = None
        if canvas is None:
            raise ValueError('no layer with an extent and no map view: give layers')
        transform = QgsCoordinateTransform(canvas.mapSettings().destinationCrs(), wgs84, project)
        add(transform.transformBoundingBox(canvas.extent()))
        origin = 'map view'
        if not intervals:
            raise ValueError('the map view has no extent in degrees')
    west, east = longitude_span(intervals)
    return ([round(west, 4), round(max(-90.0, south), 4), round(east, 4), round(min(90.0, north), 4)], origin)


def _crs_area(crs, bounds) -> Optional[Dict[str, Any]]:
    """Approximate geographic domain supplied by the local QGIS/PROJ database, if known."""
    from ...core.agent.projections import covers_bounds
    box = crs.bounds()
    if box.isNull() or box.isEmpty():
        return None
    area = [box.xMinimum(), box.yMinimum(), box.xMaximum(), box.yMaximum()]
    if not all(math.isfinite(value) for value in area):
        return None
    return {'bounds_wgs84': area, 'covers_extent': covers_bounds(area, bounds)}


def suggest_crs(layers: Optional[List[str]] = None, purpose: str = 'general') -> Dict[str, Any]:
    """Projections for the data of ``layers`` (default: the layers shown, then the view) and a purpose (general,
    areas, distances, shapes, world, web), best first; each one usable as it is by set_project_crs."""
    from qgis.core import QgsCoordinateReferenceSystem, QgsProject, QgsUnitTypes
    from ...core.agent.projections import ProjectionError, suggest
    bounds, origin = _bounds_in_degrees(layers)
    if bounds[1] >= bounds[3]:  # one point, or points on a parallel: a little room around them
        bounds[1], bounds[3] = max(-90.0, bounds[1] - 0.01), min(90.0, bounds[3] + 0.01)
    if bounds[0] == bounds[2]:
        bounds[0], bounds[2] = max(-180.0, bounds[0] - 0.01), min(180.0, bounds[2] + 0.01)
    try:
        result = suggest(bounds, purpose)
    except ProjectionError as exc:
        raise ValueError(str(exc)) from None
    current = QgsProject.instance().crs()
    rows = []
    for row in result['suggestions']:
        crs = QgsCoordinateReferenceSystem(row['crs'])
        if not crs.isValid():  # a code this PROJ does not know: left out
            continue
        rows.append(dict(row, units=QgsUnitTypes.toString(crs.mapUnits()),
                         area_of_use=_crs_area(crs, bounds), is_current=crs == current))

    # Preserve the purpose ranking, but do not recommend a national/UTM code
    # whose official domain excludes part of these data.
    def outside(row):
        return row['area_of_use'] is not None and not row['area_of_use']['covers_extent']
    rows.sort(key=outside)
    current_area = _crs_area(current, bounds) if current.isValid() else None
    issues = []
    if not current.isValid():
        issues.append('unknown_crs')
    elif current_area is not None and not current_area['covers_extent']:
        issues.append('outside_area_of_use')
    if current.isValid() and purpose in ('areas', 'distances'):
        if current.isGeographic():
            issues.append('geographic_units_for_planar_analysis')
        if current.authid() == 'EPSG:3857':
            issues.append('web_mercator_distortion')
    wanted = {'areas': 'equal-area', 'distances': 'equidistant', 'shapes': 'conformal'}.get(purpose)
    eligible = [row for row in rows if not outside(row) and (wanted is None or row['keeps'] == wanted)]
    if purpose == 'web':
        eligible = [row for row in eligible if row['crs'] == 'EPSG:3857']
    existing = next((row for row in eligible if row['is_current']), None)
    best = existing if existing is not None and not issues else next(iter(eligible), None)
    recommendation = None if best is None else {
        'crs': best['crs'], 'name': best['name'], 'why': best['why'],
        'action': 'keep' if best['is_current'] and not issues else 'change',
    }
    status = 'unsuitable' if issues else 'suitable' if existing is not None else 'not_ranked'
    return {'bounds_wgs84': bounds, 'from': origin, 'purpose': purpose, 'scale': result['scale'],
            'current': current.authid() or current.description() if current.isValid() else '',
            'current_assessment': {'status': status, 'issues': issues, 'area_of_use': current_area},
            'recommendation': recommendation,
            'analysis_note': 'Project CRS controls display. It does not reproject source data or change the input '
                             'CRS used by planar Processing algorithms. Use an appropriate analysis CRS for those '
                             'inputs; ellipsoidal measurements also depend on the project ellipsoid settings.',
            'suggestions': rows}


def select_features(layer: str, expression: str = '', clear: bool = False, add: bool = False) -> Dict[str, Any]:
    """Select the features of a vector layer matching a QGIS expression (not SQL); ``clear`` empties the selection.

    Only plain conditions: ``select_features`` is reachable by a model, and QGIS expressions can read the
    environment and the disk and write to SQLite.
    """
    from qgis.core import QgsExpression, QgsVectorLayer
    found = resolve_layer(layer)
    if found is None:
        raise ValueError(f"layer {layer!r} not found")
    if layer_kind(found) is not LayerKind.VECTOR:
        raise ValueError(f"'{found.name()}' is not a vector layer")
    if clear:
        found.removeSelection()
    else:
        problem = expression_problem(expression or '')
        if problem:
            raise ValueError(f"this expression cannot be used: {problem}")
        check = QgsExpression(expression)
        if check.hasParserError():
            raise ValueError(f"invalid QGIS expression: {check.parserErrorString()}")
        known = {field.name().lower() for field in found.fields()}
        unknown = sorted({name for name in quoted_identifiers(expression) if name.lower() not in known})
        if unknown:  # QGIS evaluates them to nothing: the user's selection would just be emptied
            raise ValueError(f"unknown field(s): {', '.join(unknown)}")
        behavior = QgsVectorLayer.SelectBehavior.AddToSelection if add else QgsVectorLayer.SelectBehavior.SetSelection
        from ..qgis.feature_ids import read_feature_ids
        from ...core.agent.limits import MAX_SELECTION_IDS
        maximum = MAX_SELECTION_IDS
        ids = read_feature_ids(found, expression, maximum + 1, protect_selection=True)
        if len(ids) > maximum:
            raise ValueError(f'more than {maximum} matching features: narrow the expression; selection unchanged')
        if add and len(set(found.selectedFeatureIds()).union(ids)) > maximum:
            raise ValueError(f'more than {maximum} selected features in total: selection unchanged')
        found.selectByIds(ids, behavior)
    return {'layer_id': found.id(), 'layer_name': found.name(), 'selected_count': found.selectedFeatureCount()}


def set_layers_visibility(layers: List[str], visible: bool) -> Dict[str, Any]:
    """Check or uncheck layers in the layer tree."""
    from qgis.core import QgsProject
    root = QgsProject.instance().layerTreeRoot()
    done, failed = [], {}
    for reference in layers:
        found = resolve_layer(reference)
        node = root.findLayer(found.id()) if found is not None else None
        if node is None:
            failed[str(reference)] = 'layer not found'
            continue
        node.setItemVisibilityChecked(bool(visible))
        done.append(found.name())
    return {'done': done, 'failed': failed, 'visible': bool(visible)}


def _probe(url: str, checked: Dict[str, str], *, timeout_ms: int = 20_000) -> Tuple[str, RemoteFile]:
    """Where a link ends once its redirects are followed, and what its server says of the file, without reading it.

    ``checked``: what the names resolved in this tool call answered (resolved_problem).
    """
    answers = {}

    def head(link: str):
        problem = resolved_problem(link, checked=checked)  # each hop: a redirect is checked by its name in follow_redirects
        if problem:
            raise ValueError(f"this link cannot be read: {problem}")
        try:
            answers[link] = fetch(link, headers={'Range': 'bytes=0-0'}, headers_only=True, timeout_ms=timeout_ms)
        except HttpFailure as exc:
            raise ValueError(f"this link did not answer: {exc}") from None
        return answers[link].status, answers[link].headers.get('location', '')

    final = follow_redirects(url, head)
    return final, remote_file(final, answers[final].status, answers[final].headers)


def _discard(path: str) -> None:
    """Remove a download that makes no layer, with its folder: each copy has one of its own."""
    data_store.discard(path)


def _download(url: str, found: RemoteFile, checked: Dict[str, str]) -> str:
    """Copy a file its server only gives whole to the project's store, in the temporary folder of QGIS.

    Bounded in size and in time, stopped by Stop, and the interface stays alive meanwhile. Each copy is written
    in a new folder of its own, under its final name: no copy a layer reads is ever replaced or removed, two
    downloads of one URL never share a file, and nothing is renamed (an antivirus holds a new file on Windows).
    ``checked``: what the names resolved in this tool call answered (resolved_problem).

    Raises:
        ValueError: Too large, too slow, cut, stopped, or refused by the server or the disk; nothing is kept.
    """
    problem = resolved_problem(url, checked=checked)
    if problem:
        raise ValueError(f"this link cannot be read: {problem}")
    if found.size > MAX_DOWNLOAD:
        raise ValueError(f"this file weighs {megabytes(found.size)}, more than the {megabytes(MAX_DOWNLOAD)} a layer "
                         f"can be made of: {_SMALLER}")
    store = data_store.store_for()
    received = [0]
    path, kept = '', False

    def keep(chunk: bytes) -> None:
        out(chunk)
        received[0] += len(chunk)

    try:
        path = store.new_path(found.name, found.size)
        with store.writer(path) as out:
            reply = fetch(url, max_bytes=MAX_DOWNLOAD, timeout_ms=DOWNLOAD_TIMEOUT_MS, sink=keep, decompress_freely=True)
        if reply.status != 200:
            raise ValueError(f"its server answered with an error ({reply.status})")
        if is_web_page(reply.headers):  # a sign-in or a captcha page, served for the file this time
            raise ValueError("its server sent a web page instead of the file")
        if not received[0]:
            raise ValueError("its server sent an empty file")
        kept = True
        return path
    except HttpFailure as exc:
        if str(exc) == TOO_LARGE:
            raise ValueError(f"this file weighs more than the {megabytes(MAX_DOWNLOAD)} a layer can be made of: "
                             f"{_SMALLER}") from None
        if str(exc) == TOO_LONG:
            raise ValueError(f"its server sent {megabytes(received[0])} in {DOWNLOAD_TIMEOUT_MS // 1000} s and had not "
                             f"finished, too slow to make a layer of it: {_SMALLER}") from None
        raise ValueError("the download was stopped" if str(exc) == STOPPED else f"the download failed: {exc}") from None
    except OSError:
        raise ValueError("the file could not be written in the temporary folder of QGIS (is the disk full?): use a "
                         "smaller extract") from None
    finally:
        if path and not kept:  # whatever ended it, Stop, QGIS closing or a full disk
            _discard(path)


def _local_source(path: str, kind: str) -> str:
    """What QGIS opens of a downloaded file: the file, the data file of a zip archive (read in it, not extracted), or a
    text file compressed whole (``.json.gz``, read in place through ``/vsigzip/``).

    Raises:
        ValueError: Not a zip or a gzip, or one that would unpack to more than GDAL is let read; the copy is removed.
    """
    if path.lower().endswith('.gz'):
        return _gzip_source(path)
    if not path.lower().endswith('.zip'):
        return path
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
    except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError, UnicodeDecodeError):
        _discard(path)
        raise ValueError("its server sent something that is not a zip archive") from None
    if sum(entry.file_size for entry in entries) > MAX_UNZIPPED:  # read on the main thread: a zip bomb would freeze it
        _discard(path)
        raise ValueError(f"this archive would unpack to more than {megabytes(MAX_UNZIPPED)}: {_SMALLER}")
    member = archive_member([entry.filename for entry in entries], kind)
    return '/vsizip/' + path.replace('\\', '/') + ('/' + member if member else '')


def _gzip_source(path: str) -> str:
    """A text file compressed whole (``.json.gz``) as GDAL reads it, in place, through ``/vsigzip/``.

    What it unpacks to is counted before GDAL is let read it, as the declared sizes of a zip are (a layer is read on
    the main thread, and a compressed bomb would freeze it): the stream is unpacked, member after member, counted and
    dropped, and stopped as soon as it passes ``MAX_UNZIPPED``. The count runs in a worker thread while the event loop
    turns, so that Stop ends it between two blocks of a mebibyte (2026-11-30: up to 2 GiB were unpacked on the main
    thread, with no Stop). The size a gzip declares in its last four bytes is not trusted. A file a server gave
    already unpacked (``Content-Encoding: gzip``, which Qt undoes) is plain text under a ``.gz`` name: it is renamed
    and read as it is.

    Raises:
        ValueError: A file that is not gzip nor text, a truncated one, one that would unpack to more than
            ``MAX_UNZIPPED``, or a count stopped by the user or too long; the copy is removed.
    """
    from .terrain import _TOO_LONG, STOPPED as READ_STOPPED, _in_background
    try:
        problem, plain = _in_background('gzip count', lambda ended: _count_gzip(path, ended))
    except ValueError as exc:  # stopped, too long, or what the count raised
        said = str(exc)
        problem = {READ_STOPPED: "the reading of the file was stopped",
                   _TOO_LONG: f"the file took too long to read: {_SMALLER}"}.get(said, said)
        plain = False
    if problem:
        _discard(path)  # after the file is closed: Windows keeps an open file
        raise ValueError(problem)
    if plain:
        renamed = path[:-3]
        try:
            os.replace(path, renamed)
        except OSError:
            _discard(path)
            raise ValueError("the file could not be written in the temporary folder of QGIS") from None
        return renamed
    return '/vsigzip/' + path.replace('\\', '/')


def _count_gzip(path: str, ended: Callable[[], str]) -> Tuple[str, bool]:
    """``(problem, plain)`` of the file at ``path``: what is wrong with it ('' when nothing), and whether it is plain
    text rather than gzip. Asks ``ended()`` between two blocks and raises ``ValueError`` with its reason once it says
    the count must end (``_in_background``)."""
    import zlib
    problem = ''
    unpacked = 0
    plain = False
    try:
        with open(path, 'rb') as stream:
            head = stream.read(4096)
            plain = head[:2] != b'\x1f\x8b'
            if plain:
                problem = '' if _looks_like_text(head) else "its server sent something that is not a gzip file"
            else:
                stream.seek(0)
                inflater, unfinished = zlib.decompressobj(wbits=31), True  # a member is open until its trailer is read
                while not problem:
                    reason = ended()
                    if reason:
                        raise ValueError(reason)
                    chunk = stream.read(1 << 20)
                    if not chunk:
                        break
                    while chunk and not problem:
                        if not unfinished:
                            chunk = chunk.lstrip(b'\0')  # the padding some tools leave after a member
                            if not chunk:
                                break
                            inflater, unfinished = zlib.decompressobj(wbits=31), True
                        unpacked += len(inflater.decompress(chunk, 1 << 20))
                        if unpacked > MAX_UNZIPPED:
                            problem = f"this file would unpack to more than {megabytes(MAX_UNZIPPED)}: {_SMALLER}"
                        elif inflater.eof:
                            chunk, unfinished = inflater.unused_data, False
                        else:
                            chunk = inflater.unconsumed_tail
                if not problem and (unfinished or not unpacked):
                    problem = "its server sent a gzip file that stops before its end"
    except (OSError, zlib.error):
        problem = "its server sent something that is not a gzip file"
    return problem, plain


def _looks_like_text(head: bytes) -> bool:
    """Whether the first bytes of a file are text (no NUL byte; UTF-8 up to a cut character at the end)."""
    if not head or b'\0' in head:
        return False
    try:
        head.decode('utf-8')
    except UnicodeDecodeError as exc:
        return exc.start >= len(head) - 3
    return True


@contextmanager
def _gdal_time_limits(active: bool):
    """GDAL reads with its own HTTP client: the timeout of QGIS does not reach it, and a mute server would hang it."""
    try:
        from osgeo import gdal
    except ImportError:
        gdal = None
    if gdal is None or not active:
        yield
        return
    names = ('GDAL_HTTP_TIMEOUT', 'GDAL_HTTP_CONNECTTIMEOUT', 'GDAL_HTTP_LOW_SPEED_TIME', 'GDAL_HTTP_LOW_SPEED_LIMIT')
    previous = [gdal.GetThreadLocalConfigOption(name) for name in names]
    for name, value in zip(names, ('60', '15', '20', '100')):
        gdal.SetThreadLocalConfigOption(name, value)
    try:
        yield
    finally:
        for name, value in zip(names, previous):
            gdal.SetThreadLocalConfigOption(name, value)


def add_layer(source: str, name: str = '', kind: str = 'vector',
              fallback_from: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Add a layer from a local data file or a public https URL; returns its summary.

    Whatever fails unexpectedly is logged with its traceback and reported by its type, so that the agent
    reads a cause instead of a bare internal error.

    A remote file is read where it is when its server gives parts of it and GDAL reads the format by parts
    (GeoPackage, FlatGeobuf, GeoTIFF, zip); any other (an export made on request, GeoJSON, CSV) is copied to the
    memory first. The user can then save the project together with its data.

    Raises:
        ValueError: Any other source, or one that cannot be opened; the message says which step failed.
    """
    try:
        return _add_layer(source, name, kind, fallback_from)
    except ValueError:
        raise
    except Exception as exc:  # a Qt or GDAL failure no step above expected: say which, the traceback is in the log
        logger.exception("add_layer failed on %s", source)
        raise ValueError(f"unexpected {type(exc).__name__} while adding this layer (details in the FilterMate log)") from None


def _add_layer(source: str, name: str, kind: str, fallback_from=None) -> Dict[str, Any]:
    from qgis.core import QgsProject, QgsRasterLayer, QgsVectorLayer
    problem = source_problem(source, allow_remote=True)
    if problem:
        raise ValueError(problem)
    if kind not in ('vector', 'raster', 'point_cloud'):
        raise ValueError("kind is vector, raster or point_cloud")
    remote = source.lower().startswith('https://')
    comparison = source_metadata.prepare_catalogue_fallback(source, fallback_from)
    if not remote and not os.path.isfile(source.split('|', 1)[0]):
        raise ValueError("this file does not exist")
    if is_point_cloud(source) or kind == 'point_cloud':
        return _add_point_cloud(source, name, remote)
    title = (name or '').strip()
    opened, copy = source, ''
    if remote:
        checked: Dict[str, str] = {}  # each name is resolved once in this call, up to 3 s that QGIS waits
        url, found = _probe(source, checked)
        if reads_in_place(url, kind, found):
            opened = gdal_source(url)
        else:
            copy = _download(url, found, checked)
            opened = _local_source(copy, kind)
        stem = (found.name[:-3] if found.name.lower().endswith('.gz') else found.name).rsplit('.', 1)[0]
        title = title or (stem if stem != 'layer' else '')  # an export with no file name keeps the end of its link
    title = title or source.rsplit('/', 1)[-1].split('?', 1)[0][:80] or 'layer'
    with _gdal_time_limits(remote and not copy):
        if kind == 'vector':
            options = QgsVectorLayer.LayerOptions(QgsProject.instance().transformContext())
        else:
            options = QgsRasterLayer.LayerOptions()
        # A file from the web may carry a style of its own (a GeoPackage, a .qml beside it): its expressions would
        # run at the first rendering, on the other layers of the project too. The user's own files keep theirs.
        options.loadDefaultStyle = not remote
        if kind == 'vector' and data_store.is_managed(opened):
            opened = data_store.vector_source(opened)  # a downloaded GeoPackage: the dock finds its table by name
        layer = QgsVectorLayer(opened, title, 'ogr', options) if kind == 'vector' \
            else QgsRasterLayer(opened, title, 'gdal', options)
    if not layer.isValid():
        # Nothing more is read from an invalid layer: its provider and its error crashed QGIS 3.22.
        if copy:
            weight = megabytes(data_store.size(copy)) if data_store.exists(copy) else '?'
            del layer
            _discard(copy)
            raise ValueError(f"the file was read from its server ({os.path.basename(copy)}, {weight}) but it holds no "
                             f"{kind} layer QGIS can open")
        if remote:
            raise ValueError(f"its server answers, but the file could not be opened as a {kind} layer where it is")
        raise ValueError(f"the source could not be opened as a {kind} layer")
    evidence = {}
    if remote:
        evidence = source_metadata.attach_file(layer, source, url, found.name, downloaded=bool(copy),
                                               catalogue_fallback=comparison)
        if kind == 'raster' and evidence.get('grid_product'):
            try:
                with _gdal_time_limits(not copy):
                    source_metadata.observe_gmrt_grid(layer, evidence)
            except (ValueError, RuntimeError, TypeError, AttributeError):
                logger.debug("Could not inspect the acquired GMRT grid", exc_info=True)
    answer = _summary(layer)
    # Placed by its kind and started in a colour of its own; a style the file brought of its own is the user's.
    return _with_replacement_source(_arranged(answer, map_coherence.settle(layer, user_file=not remote)), evidence)


def _add_point_cloud(source: str, name: str, remote: bool) -> Dict[str, Any]:
    """A local LAS or LAZ file as a point cloud layer, whatever kind was asked: its extension says what it is."""
    from qgis.core import QgsPointCloudLayer, QgsProviderRegistry
    if remote:
        raise ValueError("a point cloud is added from a local file (.las, .laz, .copc.laz), not from an address")
    if not is_point_cloud(source):
        raise ValueError("a point cloud is a .las, .laz or .copc.laz file")
    provider = 'copc' if source.lower().endswith('.copc.laz') else 'pdal'
    if QgsProviderRegistry.instance().providerMetadata(provider) is None:
        raise ValueError("this QGIS reads .copc.laz files only (it was built without PDAL)" if provider == 'pdal'
                         else "this QGIS does not read point clouds")
    title = (name or '').strip() or os.path.basename(source)[:80]
    layer = QgsPointCloudLayer(source, title, provider)
    if not layer.isValid():
        raise ValueError("the file could not be opened as a point cloud layer")  # nothing more is read from it
    answer = _summary(layer)
    return _arranged(answer, map_coherence.settle(layer))


def duplicate_layer(layer: str, name: str = '') -> Dict[str, Any]:
    """Add a second layer on the same data as ``layer``, with its style and its filter, just above it in the tree.

    For what one layer cannot show at once: an elevation raster as colors and as a hillshade, a line with a casing
    under it. Nothing is copied on disk: both layers read the same source (a layer held in memory gets a copy of its
    features).

    Raises:
        ValueError: An unknown layer, one that is neither vector nor raster, or one that cannot be opened twice.
    """
    from qgis.core import QgsProject
    found = resolve_layer(layer)
    if found is None:
        raise ValueError(f"layer {layer!r} not found")
    if not found.isValid():
        raise ValueError(f"'{found.name()}' is not available: its data source could not be opened")
    if layer_kind(found) not in (LayerKind.VECTOR, LayerKind.RASTER):
        raise ValueError(f"'{found.name()}' is a {layer_kind(found).value} layer: only vector and raster layers are "
                         "duplicated")
    from ..qgis.layer_clone import clone_layer
    copy = clone_layer(found)
    if copy is None or not copy.isValid():
        raise ValueError(f"'{found.name()}' could not be opened a second time")
    copy.setName((name or '').strip()[:200] or f"{found.name()} (copy)"[:200])
    project = QgsProject.instance()
    project.addMapLayer(copy, False)
    map_coherence.note_added(copy)
    root = project.layerTreeRoot()
    node = root.findLayer(found.id())
    parent = node.parent() if node is not None else None
    if parent is None:
        root.insertLayer(0, copy)
    else:
        parent.insertLayer(parent.children().index(node), copy)  # just above the original: drawn over it
    return _summary(copy, count_features=False)


def search_imagery(bbox: Optional[List[float]] = None, start: str = '', end: str = '', max_cloud: float = 20.0,
                   collections: Optional[List[str]] = None, limit: int = 5, platform: str = 'earth_search',
                   extra_domains: str = '', area: Any = None, fallback_platform: str = '',
                   verify_assets: Optional[List[str]] = None) -> Dict[str, Any]:
    """Scenes of a STAC catalog over an area (default: the map), with compatible GeoTIFF candidates for ``add_layer``.

    Identified scenes without compatible resources are returned in ``catalogue_only``.
    When the primary catalogue has no compatible candidates, a specified fallback gets the same search.

    ``area`` (a layer, a box in degrees or a WKT: read in EPSG:4326 when it says no CRS and its numbers are degrees on
    a projected map, as for every tool of the work area) is the area searched; it wins over ``bbox``.

    Raises:
        ValueError: An unknown catalog, an area or dates that cannot be read.
    """
    from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException, QgsProject
    kind, base = resolve_platform(platform, extra_domains)
    if kind != KIND_STAC:
        raise ValueError(f"{platform} is not a satellite imagery catalog")
    from ...core.agent import work_area as rules
    if verify_assets is not None:
        if fallback_platform:
            raise ValueError("Check assets on the catalogue that returned them. The fallback is a search option.")
        if rules.parse_area(area)[0] == 'empty' and not bbox:
            raise ValueError("Give the area or bbox to check on these satellite assets.")
        from .imagery_availability import inspect
        from .work_area import resolve
        return inspect(platform, verify_assets, resolve(area=area, bbox=bbox))
    fallback_base = ''
    if fallback_platform:
        fallback_kind, fallback_base = resolve_platform(fallback_platform, extra_domains)
        if fallback_kind != KIND_STAC:
            raise ValueError(f"{fallback_platform} is not a satellite imagery catalog")
        if fallback_base == base:
            raise ValueError("Choose different primary and fallback imagery catalogues.")
    taken, bbox_given = '', bool(bbox)
    if rules.parse_area(area)[0] != 'empty':
        from .work_area import resolve
        found = resolve(area=area)
        bbox = found.degrees()
        taken = f"; area: {found.words}" + (" (bbox was ignored: area wins)" if bbox_given else '')
    if not bbox:
        canvas = _canvas()
        wgs84 = QgsCoordinateReferenceSystem('EPSG:4326')
        try:
            rect = QgsCoordinateTransform(canvas.mapSettings().destinationCrs(), wgs84, QgsProject.instance()) \
                .transformBoundingBox(canvas.extent())
        except QgsCsException:
            raise ValueError("the map extent cannot be expressed in longitude and latitude") from None
        bbox = [max(rect.xMinimum(), -180.0), max(rect.yMinimum(), -90.0), min(rect.xMaximum(), 180.0), min(rect.yMaximum(), 90.0)]
    if not valid_day(start) or not valid_day(end):
        raise ValueError("dates are written YYYY-MM-DD")
    if len(bbox) != 4 or not (-180 <= bbox[0] <= bbox[2] <= 180 and -90 <= bbox[1] <= bbox[3] <= 90):
        raise ValueError("bbox is [west, south, east, north] in degrees")
    default = ['sentinel-2-l2a'] if platform in ('earth_search', 'copernicus_dataspace') else []
    body = stac_search_body(collections or default, list(bbox), start, end, max_cloud, limit)
    query = json.dumps(body).encode('utf-8')
    datasets, catalogue_only = _imagery_catalogue(platform, base, query, bbox)
    answer = {'platform': platform, 'requested_bbox': body['bbox'], 'query': f"{body.get('datetime', 'any date')} over {bbox}{taken}",
              'datasets': datasets, 'count': len(datasets), 'catalogue_only': catalogue_only}
    if not datasets and fallback_base:
        reason = 'no_compatible_assets' if catalogue_only else 'no_matches'
        try:
            datasets, alternate_references = _imagery_catalogue(
                fallback_platform, fallback_base, query, bbox,
                imagery_fallback={'primary_platform': platform, 'reason': reason, 'references': catalogue_only})
        except ValueError as exc:
            if str(exc).endswith(': stopped'):
                raise
            answer['fallback'] = {'platform': fallback_platform, 'status': 'unavailable', 'primary_reason': reason,
                                  'note': 'The fallback search failed. Scene and asset availability there remain unknown.'}
            return answer
        answer.update(datasets=datasets, count=len(datasets), fallback={
            'platform': fallback_platform, 'reason': reason, 'catalogue_only': alternate_references,
        })
    return answer


def _imagery_catalogue(platform, base, query, bbox, *, imagery_fallback=None):
    payload = _json_answer(platform, f"{base}/search", query, 'application/geo+json')
    if not isinstance(payload, dict) or not isinstance(payload.get('features'), list):
        raise ValueError(f"{platform} did not return a catalogue result page")
    from .work_area import footprint_relation
    scenes = parse_stac_items(payload, assess_footprint=lambda polygons: footprint_relation(polygons, bbox),
                              include_catalogue_only=True)
    for scene in scenes:
        metadata = scene["metadata"]
        metadata["requested_bbox"] = list(bbox)
        metadata["extent_relation"] = extent_relation(metadata.get("bbox"), bbox)
    scenes.sort(key=lambda scene: stac_coverage_rank(scene["metadata"]))
    datasets = [scene for scene in scenes if scene["resources"]]
    catalogue_only = [dict(scene, page=source_metadata._catalogue_link(scene.get("page")))
                      for scene in scenes if not scene["resources"]]
    candidates = datasets if imagery_fallback is None else (
        dict(scene, imagery_fallback=imagery_fallback) for scene in datasets)
    source_metadata.remember(platform, base, KIND_STAC, candidates)
    return datasets, catalogue_only


def add_service_layer(platform: str, typename: str, name: str = '', extra_domains: str = '', area: Any = None,
                      extent_wkt: str = '', crs: str = '', filter: str = '',
                      fallback_from: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Add a layer of a WFS, WMS or WMTS platform the user allowed: the plugin builds the source, for a name the
    service lists. A WFS layer is data; a WMS or WMTS layer is an image, put under the layers of the project.

    A WFS layer is added over the work area (``work_area.resolve``: ``area``, else the data of the project, else the
    map). The server is asked how many features it holds there: up to the threshold the layer is copied into the
    temporary files of the project (``mode`` copy), above it it stays on the service, cut to the area (``mode`` stream).
    The answer says which area was taken and why.

    ``filter`` (WFS only): a plain filter the server applies, set before the layer is added: the count, the copy and the
    cut are those of what it keeps, and a filter the server cannot apply entirely adds nothing.

    Raises:
        ValueError: A platform or a name the service does not offer, an area that cannot be read, a filter that is
            not plain or that the server cannot apply, a ``filter`` on an image.
    """
    from qgis.core import QgsProject
    from . import wfs_catalog
    kind, base = resolve_platform(platform, extra_domains)
    comparison = source_metadata.prepare_catalogue_fallback((base, typename), fallback_from)
    filter = (filter or '').strip()
    evidence = {'id': typename, 'platform': platform, 'service': kind, 'format': kind, 'page': base}
    if filter and kind in (KIND_WMS, KIND_WMTS):
        raise ValueError("a WMS or WMTS layer is a picture drawn by the server: it cannot be filtered by attribute. "
                         "Add the WFS layer of the same data (search_open_data on a WFS platform), and filter that")
    if kind == KIND_WFS:
        held = _held_service_layer(base, typename)
        if held is not None:
            zone = _service_zone(area, extent_wkt, crs) if area or (extent_wkt or '').strip() else None
            return _already_there(held, zone, bool(filter))
    if kind in (KIND_WMS, KIND_WMTS):
        from . import image_catalog
        project = QgsProject.instance()
        layer = image_catalog.open_layer(kind, base, typename, name, project.crs().authid())
        if not layer.isValid():
            raise ValueError(f"{typename} could not be opened")
        held = _held_image_layer(layer)
        if held is not None:
            return _already_there(held)
        source = source_metadata.attach(layer, (base, typename), fallback=dict(evidence, title=layer.name()),
                                        catalogue_fallback=comparison)
        answer = _summary(layer, count_features=False)
        # an image drawn by its server: under the data
        return _with_replacement_source(_arranged(answer, map_coherence.settle(layer, 'backdrop')), source)
    if kind != KIND_WFS:
        raise ValueError(f"{platform} is not a WFS, WMS or WMTS service: use add_layer with one of its resources")
    zone = _service_zone(area, extent_wkt, crs)  # before anything is added: an area that cannot be read adds nothing
    layer = wfs_catalog.open_layer(base, typename, name)
    if not layer.isValid():
        raise ValueError(f"{typename} could not be opened")  # nothing more is read from an invalid layer
    if filter:
        # Before the layer is in the project: a filter refused adds nothing. Asked over the work area, not over the whole
        # service (2026-11-30: validated over the whole country, the Géoplateforme took the 60 s it is given).
        _filter_service_layer(layer, filter, _zone_cut(layer, zone))
    bbox = wfs_catalog.declared_bounds(base, typename)
    try:
        requested = zone.degrees() if zone is not None else None
    except ValueError:
        requested = None
    source = source_metadata.attach(layer, (base, typename), requested_bbox=requested,
                                    fallback=dict(evidence, title=layer.name(), metadata={"bbox": bbox}),
                                    catalogue_fallback=comparison)
    answer = _summary(layer, count_features=False)
    _arranged(answer, map_coherence.settle(layer))
    if requested is not None:
        answer['requested_bbox'] = requested
    notes = []
    source_extent = source.get("metadata", {})
    if source_extent.get("extent_relation") in ("partial", "outside") or global_bounds(source_extent.get("bbox")):
        notes.append(extent_note(source_extent))
    scale = wfs_catalog.drawn_from(base, typename)
    if zone is not None:
        found = _cut_to_zone(layer, zone, geojson_source=(base, typename, requested) if not filter else None)
        if observation := found.get('vector_observation'):
            observation['attribute_filter_applied'] = bool(filter)
            if observation.get('encoding') == 'geojson':
                source['format'] = 'geojson'
            source = dict(source, vector_observation=observation)
            source_metadata.keep(layer, [source], keep_binding=True)
        answer.update(_summary(layer, count_features=False))  # the layer reads its copy now, or is cut to the area
        answer.update(found)
        notes.append(answer.pop('zone_note', ''))
    if scale and answer.get('mode') != 'copy':
        notes.append(f"drawn only closer than {scale_words(scale)}: the layer downloads what the map shows at "
                     "each move; the user changes it in the layer properties")
    if filter:
        answer['filter'] = filter
        notes.append("filtered by the server: " + ("the copy holds only what the filter keeps" if answer.get('mode') == 'copy'
                                                    else "the service sends only what the filter keeps"))
    if any(notes):
        answer['note'] = ' '.join(part for part in notes if part)
    return _with_replacement_source(answer, source)


def _zone_cut(layer, zone) -> str:
    """The cut by extent (``intersects_bbox``) of ``zone`` in the CRS of ``layer``, as ``_cut_layer_to_rect`` writes it;
    '' when there is no zone or it cannot be written there (the layer is then filtered over the whole service)."""
    if zone is None:
        return ''
    try:
        from ...filtermate_core.domain.source_capability import extent_expression
    except ImportError:  # loaded outside the plugin package (unit tests)
        from filtermate_core.domain.source_capability import extent_expression
    try:
        rect = zone.rect_in(layer.crs())
    except ValueError:
        return ''
    return extent_expression(rect.xMinimum(), rect.yMinimum(), rect.xMaximum(), rect.yMaximum()) or ''


def _filter_service_layer(layer, expression: str, cut: str = '') -> None:
    """``expression`` as the filter of a service layer not yet in the project, which the server applies.

    ``cut``: the cut by extent of the work area (:func:`_zone_cut`), set with the filter so that the server validates
    both over the area, not the filter over the whole service. At most TWO requests are made, whatever happens: the first
    with the cut; if it outlasted the delay, the same one again (the first request of a service that wakes up); if the
    server refused it, the filter alone (the cut may be what it refuses). A Stop of the user ends the wait and nothing is
    asked after it.

    Raises:
        ValueError: The filter is not a plain filter, or the server cannot apply it entirely, or did not answer in time,
            or the user stopped: nothing is added.
    """
    from ...core.agent.sql_guard import filter_problem
    from ...infrastructure.database.sql_utils import safe_set_subset_string
    from ..agent.bounded_http import on_abort
    from ..qgis.server_filter_translation import last_server_filter_error, last_server_filter_kind
    problem = filter_problem(expression)
    ok, kind = False, ''
    stopped: List[bool] = []

    def ask(text: str) -> None:
        nonlocal ok, kind
        try:
            ok = bool(safe_set_subset_string(layer, text))
        except Exception:  # a provider that refuses: nothing is added
            ok = False
        kind = '' if ok else last_server_filter_kind(layer)

    if not problem:
        forget = on_abort(lambda: stopped.append(True))  # the Stop of the agent: the wait ends, nothing is asked after it
        try:
            first = f"({closable(expression)}) AND {cut}" if cut else expression
            ask(first)
            if not ok and not stopped:
                if kind == 'timeout':
                    ask(first)  # the same request: a delay is not a refusal of the cut, and without it would be slower
                elif cut:
                    ask(expression)  # refused, for no delay: the cut may be what the server refuses
        finally:
            forget()
    if not ok:
        reason = problem
        if not reason and stopped:
            reason = "stopped by the user"
        elif not reason:
            reason = last_server_filter_error(layer) or "the server cannot apply it"
        reason = reason.rstrip(' .')
        if stopped:
            advice = ""
        elif kind in ('timeout', 'unreached'):
            # A slow service is a likely cause (the delay of the network of QGIS is the one of the filter): not a filter
            # badly written.
            advice = (". The service may be too slow for this filter: ask a smaller area, or add the layer without the "
                      "filter, copy it (local_copy), then filter the copy (apply_filter)")
        else:
            advice = ("" if "QGIS" in reason else ". Write it with the fields of the layer in double quotes, comparisons, "
                      "AND / OR, IN, LIKE")  # a QGIS too old to ask a server for a filter is not a filter badly written
        raise ValueError(f"the filter was not applied and the layer was not added: {reason}{advice}")


def _service_zone(area, extent_wkt: str, crs: str):
    """The work area of a service layer; None when there is none to take (no map here, nothing in it) and none was
    given: the layer is then added as it always was, to be read where the map shows."""
    from .work_area import resolve
    asked = bool(area) or bool((extent_wkt or '').strip())
    try:
        return resolve(area=area, extent_wkt=extent_wkt, crs=crs)
    except ValueError:
        if asked:
            raise
        return None


def _cut_to_zone(layer, zone, geojson_source=None) -> Dict[str, Any]:
    """Count what the server holds in ``zone``, cut the layer to it, then copy it when there are few features.

    The cut comes first, so that the copy holds exactly that extent and going back to the service puts the cut back (a
    service is never read whole). Returns the keys to add to the answer of the tool (``mode``, ``area``,
    ``feature_count``, ``zone_note``, ``complete`` for a copy that is not).

    Raises:
        ValueError: Stop during the count (the layer is then taken out of the project again).
    """
    from qgis.core import QgsProject
    from ...core.agent import work_area as rules
    try:
        from ...filtermate_core.domain.source_capability import split_extent_subset
    except ImportError:  # loaded outside the plugin package (unit tests)
        from filtermate_core.domain.source_capability import split_extent_subset
    from ..qgis import service_area, stream_copy as copies
    from .wfs_catalog import count_scope
    limits = copies.copy_limits()
    found: Dict[str, Any] = {'area': zone.words}
    try:
        rect = zone.rect_in(layer.crs())
    except ValueError as exc:
        from ...infrastructure.logging.redaction import mask_for_model
        found.update(mode=rules.UNKNOWN, zone_note=f"the layer stays on its service: {mask_for_model(str(exc))}")
        return found
    if geojson_source and layer.crs().authid() == 'EPSG:4326' and service_area.supported(layer):
        if acquired := _copy_wfs_geojson(layer, rect, zone, geojson_source, limits.auto_features):
            found.update(acquired)
            return found
    counted = service_area.count(layer, rect)  # under the filter of the add, when it has one
    rest_filter = split_extent_subset(layer.subsetString())[0]
    if counted.reason == 'canceled':
        name = layer.name()  # read first: the project deletes the layer it removes
        QgsProject.instance().removeMapLayer(layer.id())
        raise ValueError(f"'{name}' was not added: canceled while the server counted its features")
    mode = rules.decide(counted.count, limits.auto_features, limits.max_features)
    found['feature_count'] = counted.count if counted.count is not None else -1
    cut = _cut_layer_to_rect(layer, rect)
    observation = {}
    if counted.count is not None:
        observation['server_count'] = counted.count
        observation['count_scope'] = count_scope(rect, layer.crs())
    found['vector_observation'] = observation
    words = ''
    if mode == rules.COPY:
        from . import stream_copy as copy_tool
        try:
            # The layer is cut to the area: the copy takes that extent. Not cut (the server refused): the area itself.
            # The area was counted (under the filter of the add, which the copy asks of the server): not counted again.
            held = bool(rest_filter)
            if cut:
                copied = copy_tool.local_copy(layer.id(), server_filter=held, counted=True)
            else:
                extent_wkt, crs = _copy_area(layer, rect, zone)
                copied = copy_tool.local_copy(layer.id(), extent_wkt=extent_wkt, crs=crs, server_filter=held,
                                              counted=True)
        except ValueError as exc:
            if str(exc).endswith('canceled'):
                name = layer.name()
                QgsProject.instance().removeMapLayer(layer.id())
                raise ValueError(f"'{name}' was not added: canceled") from None
            from ...infrastructure.logging.redaction import mask_for_model
            why = mask_for_model(str(exc))
            words = (f"'{layer.name()}': {counted.count:,} features in {zone.words}: the copy was not made ({why}): the "
                     "layer stays on its service, cut to that area.").replace(',', '\u202f', 1)
            mode = rules.STREAM
        else:
            observation.update(mode=rules.COPY, copied_count=copied.get('feature_count'),
                               copy_complete=copied.get('complete'))
            observation = source_metadata.vector_observation(observation)
            found.update(mode=rules.COPY, feature_count=copied.get('feature_count', counted.count),
                         vector_observation=observation)
            if observation.get('copy_complete') is False:
                found['complete'] = False
            found['zone_note'] = rules.zone_words(layer.name(), rules.COPY, found['feature_count'], zone.words,
                                                  limits.auto_features)
            if source_metadata.copy_count_differs(observation):
                found['zone_note'] += ' The copy count differs from the service count for that request.'
            return found
    found['mode'] = observation['mode'] = mode
    observation['area_filter_applied'] = cut
    words = words or rules.zone_words(layer.name(), mode, counted.count, zone.words, limits.auto_features)
    if counted.count is None and counted.reason:
        words += f" (not counted: {counted.reason})"
    if not cut:
        words += (" The server did not take the area as a filter: the layer reads what the map shows, as a layer of "
                  "a service does.")
    found['zone_note'] = words
    return found


def _copy_wfs_geojson(layer, rect, zone, source, limit) -> Optional[Dict[str, Any]]:
    """Use a complete, bounded alternate representation of the same unfiltered WFS layer."""
    from qgis.core import QgsProject
    from . import stream_copy, wfs_catalog

    project = QgsProject.instance()
    layer_id = layer.id()
    try:
        window = wfs_catalog.geojson_window(*source, limit)
        if project.mapLayer(layer_id) is None:
            raise RuntimeError('The WFS layer was removed during its acquisition')
        if window is None or layer.subsetString():
            return None
        extent_wkt, crs = _copy_area(layer, rect, zone)
        copied = stream_copy.local_copy(layer_id, extent_wkt=extent_wkt, crs=crs, counted=True, geojson=window)
    except ValueError as exc:
        if str(exc).endswith('canceled'):
            project.removeMapLayer(layer_id)
            raise
        if project.mapLayer(layer_id) is None:
            raise
        logger.debug('The bounded GeoJSON copy was unavailable, using the WFS provider: %s', exc)
        return None
    count = copied['feature_count']
    outside = window.count - count
    observation = {'mode': 'copy', 'copy_complete': True, 'area_filter_applied': True, 'encoding': 'geojson',
                   'server_count': window.count, 'copied_count': count, 'outside_count': outside,
                   'count_scope': {'crs': 'EPSG:4326', 'bbox': source[2]}}
    note = f"A bounded WFS GeoJSON response supplied the local copy of {count} features."
    if outside:
        note += f" Of the {window.count} features received, {outside} had bounds outside the requested area."
    return {'mode': 'copy', 'feature_count': count, 'vector_observation': observation, 'zone_note': note}


def _copy_area(layer, rect, zone) -> Tuple[str, str]:
    """``(extent_wkt, crs)`` of the area of a copy for ``local_copy``, which takes a CRS by its authid only.

    ``rect`` in the CRS of the layer. A layer in a CRS of its own has no authid (with "", ``local_copy`` read the numbers
    in the CRS of the map, and copied another place): the area then goes in the CRS it was given in.

    Raises:
        ValueError: Neither CRS has an authid.
    """
    from qgis.core import QgsGeometry
    if layer.crs().authid():
        return QgsGeometry.fromRect(rect).asWkt(), layer.crs().authid()
    if zone.crs.authid():
        return zone.wkt(), zone.crs.authid()
    raise ValueError(f"'{layer.name()}' and {zone.words} have no CRS known by an identifier (EPSG:...)")


def _cut_layer_to_rect(layer, rect) -> bool:
    """The layer, on its service, cut to ``rect`` (the CRS of the layer) by a filter the server applies; its own filter
    stays. False when the server did not take it. The cut is kept with the layer as its work area
    (``work_area_cut.remember_cut``): a filter written over it does not lose it."""
    try:
        from ...filtermate_core.domain.source_capability import extent_expression, split_extent_subset
    except ImportError:  # loaded outside the plugin package (unit tests)
        from filtermate_core.domain.source_capability import extent_expression, split_extent_subset
    from ...infrastructure.database.sql_utils import safe_set_subset_string
    box = extent_expression(rect.xMinimum(), rect.yMinimum(), rect.xMaximum(), rect.yMaximum())
    if box is None:
        return False
    rest, _clip, _clean = split_extent_subset(layer.subsetString())
    subset = f"({closable(rest)}) AND {box}" if rest else box
    try:
        cut = bool(safe_set_subset_string(layer, subset))
    except Exception:
        return False
    if cut:
        from ..qgis.work_area_cut import remember_cut
        remember_cut(layer, box)
    return cut


def _service_parts(source: str, provider: str):
    """``(url, typename)`` of a WFS source, '' for what it does not say."""
    from qgis.core import QgsDataSourceUri
    from .wfs_catalog import canonical_service

    uri = QgsDataSourceUri(source or '')
    typename = uri.param('typename') or ''
    return canonical_service(uri.param('url') or '', typename), typename


def _held_service_layer(base: str, typename: str):
    """The layer of the project that reads this WFS layer of this service, or its local copy; None when there is none.

    2026-11-29: a model that wanted a layer over several areas added it eight times in one turn (Bât_t2 ... Bât_t9), after
    a copy of ten minutes: nine layers of the same buildings. A layer of the same service and name is the one answered.
    """
    from qgis.core import QgsProject, QgsVectorLayer
    from ..qgis import stream_copy
    for layer in QgsProject.instance().mapLayers().values():
        try:
            if not isinstance(layer, QgsVectorLayer) or not layer.isValid():  # a broken layer is no answer
                continue
            record = stream_copy.record_of(layer)
            source, provider = ((record.stream_source, record.stream_provider) if record is not None
                                else (layer.source(), layer.providerType()))
            if (provider or '').lower() == 'wfs' and _service_parts(source, provider) == (base, typename):
                return layer
        except (RuntimeError, AttributeError):
            continue
    return None


def _held_image_layer(candidate):
    """The image layer of the project that is the one just opened (same source), or its still image copy."""
    from qgis.core import QgsProject, QgsRasterLayer
    from ..qgis import stream_copy
    wanted = candidate.source()
    for layer in QgsProject.instance().mapLayers().values():
        try:
            if not isinstance(layer, QgsRasterLayer) or not layer.isValid():
                continue
            record = stream_copy.record_of(layer)
            if (record.stream_source if record is not None else layer.source()) == wanted:
                return layer
        except (RuntimeError, AttributeError):
            continue
    return None


def _existing_extent_relation(layer, record, zone):
    """Compare the new request with the current copy or spatial filter, without reading the server."""
    from qgis.core import QgsCoordinateReferenceSystem, QgsRectangle
    try:
        from ...filtermate_core.domain.source_capability import split_extent_subset
    except ImportError:  # loaded outside the plugin package (unit tests)
        from filtermate_core.domain.source_capability import split_extent_subset

    crs = layer.crs()
    if record is not None:
        bounds = record.extent
        if record.crs:
            crs = QgsCoordinateReferenceSystem(record.crs)
    else:
        _, bounds, clean = split_extent_subset(layer.subsetString())
        if not clean or bounds is None:
            return 'unknown'
    if not crs.isValid() or not zone.crs.isValid():
        return 'unknown'
    try:
        wanted = zone.rect_in(crs)
    except ValueError:
        return 'unknown'
    actual = QgsRectangle(*bounds)
    if actual.isEmpty():
        return 'outside'
    if actual.contains(wanted):
        return 'within'
    return 'partial' if actual.intersects(wanted) else 'outside'


def _already_there(layer, zone=None, filter_asked: bool = False) -> Dict[str, Any]:
    """The answer of add_service_layer for a layer the project already holds: that layer, and the way to go on.

    ``zone``: the area explicitly requested in this call. The layer keeps the area it already has.
    ``filter_asked``: the call gave a filter; it is not applied to a layer that is there, apply_filter does."""
    answer = _summary(layer, count_features=False)
    answer['existing'] = True
    subset = layer.subsetString() if hasattr(layer, 'subsetString') else ''
    from ..qgis import stream_copy
    record = stream_copy.record_of(layer)
    kept = record is not None and record.server_filter  # a copy of what a filter kept: the rest is on the service only
    if kept:
        held = (f" It is a copy that holds only what its filter kept ({record.subset[:200]}): clear_filters does not "
                "bring the rest back, local_copy with action back reads the whole service.")
    else:
        from ..qgis.work_area_cut import cut_alone
        area = cut_alone(layer) if subset else ''
        if area and area == subset.strip():
            held = " It is cut to its work area, with no filter."
        else:
            held = (f" It is filtered now ({subset[:200]}): clear_filters gives all of {'its work area' if area else 'it'}."
                    if subset else '')
    other = ''
    if zone is not None:
        try:
            answer['requested_bbox'] = zone.degrees()
        except ValueError:
            pass
        relation = _existing_extent_relation(layer, record, zone)
        answer['existing_extent_relation'] = relation
        other = " The area asked was not applied to it. " + {
            'within': "The current layer's recorded area contains the requested area.",
            'partial': "The current layer's recorded area covers only part of the requested area.",
            'outside': "The current layer's recorded area lies outside the requested area.",
            'unknown': "The area of the current layer could not be verified against the request.",
        }[relation]
        if record is not None and not record.complete:
            other += " The copy was incomplete."
    if filter_asked:
        other += (" The filter asked was not applied to it: local_copy with action back first, then apply_filter." if kept
                  else " The filter asked was not applied to it: apply_filter does.")
    answer['note'] = (f"'{layer.name()}' already reads this layer of the service: it was not added again.{held}{other} One "
                      "layer holds one area: to work on another area of it, local_copy it (action back first when it is "
                      "a copy, then action copy with the area), never add it again.")
    return answer


def _basemap_template(platform: str, extra_domains: str) -> str:
    try:
        kind, template = resolve_platform(platform, extra_domains)
    except ValueError:
        raise ValueError(f"{platform!r} is not a basemap of the list") from None
    if kind != KIND_XYZ:
        raise ValueError(f"{platform} is not a basemap: it is searched with search_open_data")
    problem = template_problem(template) or access_problem(template)
    if problem:
        raise ValueError(problem)
    return template


def _map_place() -> Optional[Tuple[float, float]]:
    """Longitude and latitude of the middle of the map, when QGIS has a map here."""
    from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException, QgsProject
    try:
        canvas = _canvas()
        to_degrees = QgsCoordinateTransform(canvas.mapSettings().destinationCrs(),
                                            QgsCoordinateReferenceSystem('EPSG:4326'), QgsProject.instance())
        point = to_degrees.transform(canvas.extent().center())
    except (ValueError, QgsCsException):
        return None
    if not (-180.0 <= point.x() <= 180.0 and -90.0 <= point.y() <= 90.0):
        return None
    return point.x(), point.y()


def check_basemap(platform: str, extra_domains: str = '') -> Dict[str, Any]:
    """Ask the server of a basemap the user allowed for a tile: QGIS opens an XYZ layer without asking anything.

    The tile where the map is, then a known covered point for regional sources or a quarter of the world. An image
    is required. An empty answer or a redirect
    does not prove a tile can be drawn, and must not turn a connection test green or add an unverified layer.

    Raises:
        ValueError: The server gave no tile; the message says what it answered.
    """
    template = _basemap_template(platform, extra_domains)
    listed = known(template)
    problem = ''
    for url in sample_tiles(template, _map_place(), listed.zmax if listed is not None else DEFAULT_ZMAX,
                            listed.sample_place if listed is not None else None):
        try:
            reply = fetch(url, max_bytes=MAX_PAYLOAD, timeout_ms=BASEMAP_TIMEOUT_MS)
        except HttpFailure as exc:
            raise ValueError(f"the server of this basemap did not answer: {exc}") from None
        if reply.status == 200 and is_image(reply.content):
            return {'platform': platform, 'status': reply.status}
        if reply.status in (301, 302, 303, 307, 308):
            problem = "the server of this basemap redirects: use the final tile template in Sources"
        elif reply.status in (200, 204):
            problem = "the server of this basemap answers, but not with an image"
        else:
            problem = f"the server of this basemap answered with an error ({reply.status})"
    raise ValueError(problem + ": check its address, or move the map over the area it covers")


def add_basemap(platform: str, name: str = '', extra_domains: str = '') -> Dict[str, Any]:
    """Add a web basemap the user allowed, under every layer of the project: the plugin builds the source.

    One tile is asked first, so that a server that is down or an address that serves no image is said here
    instead of showing as an empty map.
    """
    from qgis.core import QgsRasterLayer
    template = _basemap_template(platform, extra_domains)
    check_basemap(platform, extra_domains)
    listed = known(template)
    title = (name or '').strip() or (listed.title if listed is not None else default_title(template))
    layer = QgsRasterLayer(xyz_uri(template, listed.zmax if listed is not None else DEFAULT_ZMAX), title, 'wms')
    if not layer.isValid():
        raise ValueError(f"{platform} could not be opened as a basemap")  # nothing more is read from an invalid layer
    if listed is not None:
        metadata = layer.metadata()
        metadata.setRights([listed.attribution])
        layer.setMetadata(metadata)
    answer = _summary(layer, count_features=False)
    # with the images at the bottom: never over the data
    return _arranged(answer, map_coherence.settle(layer, 'backdrop'))


def _has_unsaved_edits(layer) -> bool:
    try:
        return bool(layer.isEditable() and layer.isModified())
    except (AttributeError, RuntimeError):  # a raster, a layer going away
        return False


def remove_layers(layers: List[str]) -> Dict[str, Any]:
    """Remove layers from the project (their files stay).

    Every reference is read before anything goes: one layer listed twice by its name is one layer. The second time took
    the next layer of that name away too (2026-12-25)."""
    from qgis.core import QgsProject
    project = QgsProject.instance()
    done, failed, wanted = [], {}, {}
    for reference in layers:
        found = resolve_layer(reference)
        if found is None:
            failed[str(reference)] = 'layer not found'
        else:
            wanted[found.id()] = found.name()
    for layer_id, name in wanted.items():
        found = project.mapLayer(layer_id)
        if found is None:  # gone with one before it
            done.append(name)
            continue
        if _has_unsaved_edits(found):
            # Removed, they would be lost for good: undoing the turn brings the layer back, not its edit buffer.
            failed[name] = 'has unsaved edits: the user saves or drops them in QGIS first'
            continue
        done.append(name)
        project.removeMapLayer(layer_id)
    return {'done': done, 'failed': failed}


def _json_answer(platform: str, url: str, body: Optional[bytes] = None, accept: str = 'application/json') -> Any:
    """The JSON answer of a platform of the list, at ``url``: an address built on the one of the platform.

    What its name resolves to is not judged (resolved_problem): the user chose it, and a local mirror or a portal
    of the user's own network resolves to a local address. A link a portal gives is never asked here.
    """
    headers = {'Accept': accept}
    if body is not None:
        headers['Content-Type'] = 'application/json'
    problem = ''
    for timeout_ms in SEARCH_TIMEOUTS_MS:
        try:
            reply = fetch(url, body=body, headers=headers, max_bytes=MAX_PAYLOAD, timeout_ms=timeout_ms)
        except HttpFailure as exc:
            problem = f"{platform} did not answer: {exc}"
            if str(exc) != TOO_LONG:  # stopped, refused, too large: asking again would not change it
                raise ValueError(problem) from None
            continue
        if reply.status in _OVERLOADED:
            problem = f"{platform} answered with an error ({reply.status})"
            continue
        if reply.status != 200:
            raise ValueError(f"{platform} answered with an error ({reply.status})")
        try:
            return json.loads(reply.content.decode('utf-8'))
        except (ValueError, RecursionError):  # the error page of an overloaded platform comes with a 200 too
            problem = f"{platform} answered with something that is not JSON"
    raise ValueError(problem + _ELSEWHERE)


def find_place(query: str, platform: str = 'ign_geocoder', limit: int = 5, extra_domains: str = '') -> Dict[str, Any]:
    """Ask a geocoder the user allowed where a place is; each answer comes with the extent to zoom to (EPSG:4326)."""
    try:
        kind, base = resolve_platform(platform, extra_domains)
    except ValueError:
        raise ValueError(f"{platform!r} is not a geocoder of the list") from None
    if kind != KIND_GEOCODER:
        raise ValueError(f"{platform} does not find places")
    places = parse_places(_json_answer(platform, geocode_url(base, query, limit)))
    return {'platform': platform, 'query': query, 'places': places, 'count': len(places)}


def search_open_data(query: str, platform: str = 'datagouv', limit: int = 10, extra_domains: str = '',
                     area: Any = None, resource_url: Optional[str] = None) -> Dict[str, Any]:
    """Find datasets or check one exact resource on an explicit area without adding it."""
    kind, base = resolve_platform(platform, extra_domains)
    file_catalogue = kind in FILE_CATALOGUE_KINDS
    map_service = kind in (KIND_WMS, KIND_WMTS)
    if resource_url is not None or (area is not None and (kind == KIND_WFS or map_service)):
        if not area or (isinstance(area, str) and not area.strip()):
            raise ValueError("Give the area to check on the resource.")
        from . import work_area
        if resource_url is not None:
            if not file_catalogue:
                raise ValueError("A file check needs a data.gouv.fr, Opendatasoft or CKAN catalogue.")
            recorded = source_metadata.candidate(resource_url)
            if not recorded or (recorded.get('platform'), recorded.get('service'), recorded.get('id')) != (
                    platform, kind, query.strip()):
                raise ValueError("Search the enabled catalogue first, then give its exact dataset identifier and resource URL.")
            from .file_availability import inspect
            dataset = inspect(resource_url, recorded, work_area.resolve(area=area))
            source_metadata.remember_file_preview(platform, dataset, resource_url)
        elif map_service:
            from . import image_catalog
            dataset = image_catalog.inspect(kind, base, query.strip(), work_area.resolve(area=area))
        else:
            from . import wfs_catalog
            dataset = wfs_catalog.inspect(base, query.strip(), work_area.resolve(area=area))
        if resource_url is None:
            declared = {key: value for key, value in dataset.get("metadata", {}).items()
                        if key not in ("requested_bbox", "extent_relation")}
            candidate = dict(dataset, metadata=declared)
            if kind == KIND_WFS:
                candidate["wfs_preview"] = dict(dataset["availability"], bbox=dataset["metadata"]["requested_bbox"])
            source_metadata.remember(platform, base, kind, [candidate])
        return {'platform': platform, 'query': query, 'datasets': [dataset], 'count': 1}
    requested = None
    if area is not None:
        if not file_catalogue:
            raise ValueError("An area check needs a WFS, WMS, WMTS or file catalogue.")
        if not area or (isinstance(area, str) and not area.strip()):
            raise ValueError("Give the area to check on the resource.")
        from . import work_area
        requested = work_area.resolve(area=area).degrees()
    if kind == KIND_XYZ:
        raise ValueError(f"{platform} is a basemap, there is nothing to search in it: add it with add_basemap")
    if kind == KIND_GEOCODER:
        raise ValueError(f"{platform} finds places, not datasets: ask it with find_place")
    if kind == KIND_WFS:
        from . import wfs_catalog
        datasets = wfs_catalog.search(base, query, max(1, min(int(limit), 20)))
    elif map_service:
        from . import image_catalog
        datasets = image_catalog.search(kind, base, query, max(1, min(int(limit), 20)))
    else:
        url = search_url(kind, base, query, limit)
        payload = _json_answer(platform, url)
        records = payload
        if kind == KIND_CKAN and isinstance(payload, dict):
            records = payload.get('result') if payload.get('success') is not False else None
        key = 'data' if kind == KIND_DATAGOUV else 'results'
        if not isinstance(records, dict) or not isinstance(records.get(key), list):
            raise ValueError(f"{platform} did not return a catalogue result page")
        datasets = parse_results(kind, payload, base)
    source_metadata.remember(platform, base, kind, datasets)
    if requested is not None:
        for dataset in datasets:
            metadata = dataset.setdefault('metadata', {})
            metadata.update(requested_bbox=requested, extent_relation=extent_relation(metadata.get('bbox'), requested))
            if dataset.get('resources'):
                dataset['availability'] = {'status': 'not_checked', 'note': (
                    'Select a resource_url from this result and call search_open_data again with the exact '
                    'dataset identifier and area to verify the file.')}
    return {'platform': platform, 'query': query, 'datasets': datasets, 'count': len(datasets)}
