# -*- coding: utf-8 -*-
"""The work area of the agent in QGIS: one cascade for every tool that takes an area (2026-11-29).

The rules and the words are ``core/agent/work_area.py``. A tool calls :func:`resolve` with what the request said
(``area``, or the older ``extent_wkt`` + ``crs``, or a box in degrees) and gets the area, in its own CRS, with the words
that say which rung of the cascade was taken:

1. what the request names: a layer of the project, a WKT, a box;
2. else the extent of the data of the project: the layers that hold their data here (a file, a copy, a layer cut to an
   area), never the world a web service covers, nor a basemap;
3. else what the map shows.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, List, Optional, Tuple

from ...core.agent import work_area as rules
try:
    from ...filtermate_core.domain.source_capability import split_extent_subset
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.source_capability import split_extent_subset


@dataclass
class ResolvedArea:
    """An area and where it comes from. ``rect`` is a ``QgsRectangle`` in ``crs``."""

    kind: str
    label: str
    rect: Any
    crs: Any
    chosen: bool = False  # the user chose it in the panel (the chip under the line), the request named none
    ignored: str = ""  # what the request gave too and this area won over (``extent_wkt``): said in the answer

    @property
    def words(self) -> str:
        """Which area was taken, for the answer of a tool."""
        words = rules.describe(self.kind, self.label)
        words = words + " (chosen in the panel)" if self.chosen else words
        return f"{words} ({self.ignored} was ignored: area wins)" if self.ignored else words

    def rect_in(self, crs, require_area: bool = True) -> Any:
        """The extent in ``crs`` (its bounding box once transformed); ``require_area`` False: a point or a line is allowed.

        Raises:
            ValueError: The area lies outside where ``crs`` is defined.
        """
        from qgis.core import QgsCoordinateTransform, QgsCsException, QgsProject, QgsRectangle
        rect = QgsRectangle(self.rect)
        if crs is not None and crs.isValid() and self.crs.isValid() and crs != self.crs:
            try:
                rect = QgsCoordinateTransform(self.crs, crs, QgsProject.instance()).transformBoundingBox(rect)
            except QgsCsException:
                raise ValueError(f"{self.words} cannot be expressed in {crs.authid() or 'that CRS'}") from None
        if not _finite(rect) and (require_area or not all(math.isfinite(v) for v in (
                rect.xMinimum(), rect.yMinimum(), rect.xMaximum(), rect.yMaximum()))):
            raise ValueError(f"{self.words} has no usable extent")
        return rect

    def wkt(self) -> str:
        """The area as the WKT of its rectangle, in its own CRS (what ``extent_wkt`` takes, with ``crs_authid``)."""
        from qgis.core import QgsGeometry
        return QgsGeometry.fromRect(self.rect).asWkt()

    @property
    def crs_authid(self) -> str:
        return self.crs.authid() or self.crs.toWkt()

    def degrees(self) -> List[float]:
        """``[west, south, east, north]`` on the globe; a ValueError for an area of no extent or off the globe."""
        from qgis.core import QgsCoordinateReferenceSystem
        if not self.crs.isValid():
            raise ValueError(f"{self.words} has no coordinate system: give the area as a box in degrees")
        rect = self.rect_in(QgsCoordinateReferenceSystem("EPSG:4326"), require_area=False)
        box = [max(rect.xMinimum(), -180.0), max(rect.yMinimum(), -90.0), min(rect.xMaximum(), 180.0),
               min(rect.yMaximum(), 90.0)]
        if not (box[0] < box[2] and box[1] < box[3]):
            raise ValueError(f"{self.words} is a point or a line: give an extent, such as the extent_wkt of find_place "
                             "or of map_context")
        return box


def footprint_relation(polygons, bbox):
    """Compare a validated catalogue footprint with the rectangle sent in a STAC search."""
    from qgis.core import QgsGeometry, QgsPointXY, QgsRectangle

    if not polygons or bbox[0] >= bbox[2] or bbox[1] >= bbox[3]:
        return "unknown"
    footprint = QgsGeometry.fromMultiPolygonXY([[[QgsPointXY(x, y) for x, y in ring] for ring in polygon]
                                                for polygon in polygons])
    if not footprint.isGeosValid():
        return "unknown"
    wanted = QgsGeometry.fromRect(QgsRectangle(*bbox))
    if not footprint.intersects(wanted):
        return "outside"
    if footprint.contains(wanted):
        return "within"
    overlap = footprint.intersection(wanted)
    if overlap.lastError():
        return "unknown"
    return "partial" if overlap.area() > 0 else "outside"


def _finite(rect) -> bool:
    return (not rect.isNull() and not rect.isEmpty()
            and all(math.isfinite(value) for value in (rect.xMinimum(), rect.yMinimum(), rect.xMaximum(),
                                                       rect.yMaximum())))


def _map_crs():
    from .terrain import _canvas_crs
    return _canvas_crs()


def _remote_raster(layer) -> bool:
    provider = (layer.providerType() or "").lower()
    source = (layer.source() or "").lower()
    return (provider not in ("gdal", "virtualraster") or source.startswith(("http", "/vsicurl", "/vsis3"))
            or "url=" in source)


def _memory_extent(layer, limit: int = 100_000):
    """The extent of the features of a memory layer, read from them (at most ``limit``): QGIS 3.22 does not update it."""
    from qgis.core import QgsFeatureRequest, QgsRectangle
    west = south = float('inf')
    east = north = float('-inf')
    for index, feature in enumerate(layer.getFeatures(QgsFeatureRequest().setNoAttributes())):
        if index >= limit:
            break
        geometry = feature.geometry()
        if geometry is not None and not geometry.isNull():
            box = geometry.boundingBox()
            west, south = min(west, box.xMinimum()), min(south, box.yMinimum())
            east, north = max(east, box.xMaximum()), max(north, box.yMaximum())
    return QgsRectangle(west, south, east, north) if west <= east and south <= north else QgsRectangle()


def data_extent(layer) -> Optional[Tuple[Any, Any]]:
    """``(rect, crs)`` of what ``layer`` holds here, or None: a web service on its service (its extent is the world it
    covers: its layer cut to an area gives that area), a basemap, a layer with nothing or without an extent."""
    from qgis.core import QgsRasterLayer, QgsVectorLayer
    try:
        if not layer.isValid() or not layer.isSpatial():
            return None
        crs = layer.crs()
        if isinstance(layer, QgsVectorLayer):
            from ..qgis.source_capability_probe import capability_for_layer
            capability = capability_for_layer(layer)
            if capability is not None and capability.is_remote_service:
                from qgis.core import QgsRectangle
                _rest, clip, _clean = split_extent_subset(layer.subsetString())
                return (QgsRectangle(*clip), crs) if clip is not None else None
            rect = layer.extent()
            if not _finite(rect) and layer.providerType() == 'memory':
                rect = _memory_extent(layer)  # a memory layer filled just now (QGIS 3.22) keeps an empty extent
        elif isinstance(layer, QgsRasterLayer):
            if _remote_raster(layer):
                return None
            rect = layer.extent()
        else:
            from qgis.core import QgsPointCloudLayer
            source = (layer.source() or "").lower()
            if not isinstance(layer, QgsPointCloudLayer) or source.startswith(("http", "/vsicurl")) or "url=" in source:
                return None  # vector tiles, a mesh, a plugin layer: what they draw is no data of the project
            rect = layer.extent()
        return (rect, crs) if _finite(rect) else None
    except (RuntimeError, AttributeError):
        return None


def project_extent(project=None) -> Optional[Tuple[Any, Any, int]]:
    """``(rect, crs, layers)``: what the data of the project cover together, in the CRS of the map; None without any."""
    from qgis.core import QgsCoordinateTransform, QgsCsException, QgsProject, QgsRectangle
    project = project or QgsProject.instance()
    layers = [(layer, found) for layer in project.mapLayers().values() for found in [data_extent(layer)]
              if found is not None and found[1].isValid()]
    if not layers:
        return None
    target = _map_crs()
    if not target.isValid():
        target = layers[0][1][1]  # a project that has no system yet (the first layer gives it one): that of its first layer
    west = south = float('inf')
    east = north = float('-inf')
    used = 0
    for _layer, (rect, crs) in layers:
        try:
            if crs != target:
                rect = QgsCoordinateTransform(crs, target, project).transformBoundingBox(rect)
        except QgsCsException:
            continue
        if _finite(rect):
            west, south = min(west, rect.xMinimum()), min(south, rect.yMinimum())
            east, north = max(east, rect.xMaximum()), max(north, rect.yMaximum())
            used += 1
    total = QgsRectangle(west, south, east, north) if used else None
    return (total, target, used) if used and _finite(total) else None


def view_extent() -> Tuple[Any, Any]:
    """``(rect, crs)`` of the visible map.

    Raises:
        ValueError: No map here, or a map with nothing in it (an empty extent: zoom to a place first).
    """
    from .project_control import _canvas
    try:
        canvas = _canvas()
    except ValueError:
        raise ValueError("QGIS has no map here: give the area (area, as a layer name, a box or a WKT)") from None
    rect = canvas.extent()
    if not _finite(rect):
        raise ValueError("the map shows nothing yet (an empty extent): zoom to a place first, or give the area")
    return rect, canvas.mapSettings().destinationCrs()


def _given_crs(authid: str, default):
    if (authid or "").strip():
        from .terrain import _named_crs
        return _named_crs(authid)
    return default


_SCOPE, _KEY = "FilterMate", "agent_work_area"


def wkt_geometry(wkt: str):
    """The geometry of the WKT a request wrote for an extent, its points put back two by two when it has no comma
    between them and one way only to be read (``rules.repaired_wkt``); a null geometry when QGIS cannot read it, which
    the tool says in its own words.

    Raises:
        ValueError: No comma between its points and more than one way to read them: what to write is said.
    """
    from qgis.core import QgsGeometry
    wkt, _repaired, problem = rules.repaired_wkt(wkt)
    if problem:
        raise ValueError(problem)
    return QgsGeometry.fromWkt(wkt)


def choice(project=None) -> str:
    """What the user chose in the panel, as ``core.agent.work_area.choice_text`` writes it ('' for none)."""
    from qgis.core import QgsProject
    project = project or QgsProject.instance()
    try:
        text = project.readEntry(_SCOPE, _KEY, "")[0]
    except (RuntimeError, AttributeError):
        return ""
    return rules.choice_text(*rules.parse_choice(text))


def set_choice(kind: str, value: str = "", project=None) -> str:
    """Keep the area the user chose with the project (``kind`` '' for automatic: the cascade); returns what was kept."""
    from qgis.core import QgsProject
    project = project or QgsProject.instance()
    text = rules.choice_text(kind, value)
    if text:
        project.writeEntry(_SCOPE, _KEY, text)
    else:
        project.removeEntry(_SCOPE, _KEY)
    return text


def _chosen_area(project) -> Optional[ResolvedArea]:
    """The area the user chose in the panel, when it can be taken now; None for the cascade (nothing chosen, or a choice
    that cannot be satisfied now: a layer gone, a project without data, no map)."""
    kind, value = rules.parse_choice(choice(project))
    try:
        if kind == rules.CHOSEN_LAYER:
            layer = project.mapLayer(value)
            found = data_extent(layer) if layer is not None else None
            if found is None:
                return None
            return _checked(ResolvedArea(rules.GIVEN, f"layer '{layer.name()}'", found[0], found[1], chosen=True))
        if kind == rules.CHOSEN_PROJECT:
            found = project_extent(project)
            if found is None:
                return None
            return _checked(ResolvedArea(rules.PROJECT, f"{found[2]} layer(s)", found[0], found[1], chosen=True))
        if kind == rules.CHOSEN_VIEW:
            rect, view_crs = view_extent()
            return _checked(ResolvedArea(rules.VIEW, "", rect, view_crs, chosen=True))
    except (ValueError, RuntimeError):
        return None
    return None


def layer_choices(project=None, limit: int = 40, chosen: str = "") -> List[Tuple[str, str]]:
    """``(id, name)`` of the layers of the project that hold data here (an extent to take), by name, at most ``limit``;
    the layer ``chosen`` (an id) is always among them."""
    from qgis.core import QgsProject
    project = project or QgsProject.instance()
    found = []
    for layer in project.mapLayers().values():
        if data_extent(layer) is not None:
            found.append((layer.id(), layer.name()))
    found.sort(key=lambda item: item[1].lower())
    kept = found[:limit]
    return kept + [item for item in found[limit:] if item[0] == chosen]


def resolve(area: Any = None, extent_wkt: str = "", crs: str = "", bbox: Optional[List[float]] = None,
            project=None) -> ResolvedArea:
    """The work area for a request: what it names, else the area the user chose in the panel, else the cascade.

    Args:
        area: A layer of the project (name or id), a WKT (``SRID=2154;POLYGON(...)`` names its CRS), a box
            ``[west, south, east, north]`` in degrees, or the words ``project`` / ``view`` to force a rung. It wins
            over ``extent_wkt``, which the answer then says was ignored.
        extent_wkt, crs: The older way to give a WKT and its CRS: ``crs`` is the CRS of ``extent_wkt`` and of nothing
            else (a WKT of ``area`` names its own with ``SRID=n;``). With no CRS said, a WKT is in the CRS of the map,
            unless the map is projected and the numbers are degrees (``rules.wkt_crs``: the extent of find_place).
        bbox: The older box in degrees (``search_imagery``).

    Raises:
        ValueError: The area cannot be read, names no layer, or there is none to take (a map with nothing in it).
    """
    found = _resolve(area, extent_wkt, crs, bbox, project)
    if (extent_wkt or "").strip() and rules.parse_area(area)[0] != "empty":
        found.ignored = "extent_wkt"
    return found


def _resolve(area, extent_wkt, crs, bbox, project) -> ResolvedArea:
    from qgis.core import QgsCoordinateReferenceSystem, QgsGeometry, QgsProject
    project = project or QgsProject.instance()
    kind, value = rules.parse_area(area)
    crs_of_wkt = ""  # ``crs`` says the CRS of ``extent_wkt``, never that of the WKT of ``area``
    if kind == "empty" and (extent_wkt or "").strip():
        kind, value = "wkt", (extent_wkt, "")
        crs_of_wkt = crs
    elif kind == "empty" and bbox:
        kind, value = rules.parse_area(list(bbox))
    if kind == "empty":
        chosen = _chosen_area(project)
        if chosen is not None:
            return chosen
    if kind == "wkt":
        wkt, authid = value
        wkt, repaired, problem = rules.repaired_wkt(wkt)  # points written with no comma between them
        if problem:
            raise ValueError(problem)
        geometry = QgsGeometry.fromWkt(wkt)
        if geometry.isNull() or geometry.isEmpty():
            raise ValueError("the WKT of the area could not be read")
        rect, map_crs = geometry.boundingBox(), _map_crs()
        read_in = rules.wkt_crs(authid or crs_of_wkt, (rect.xMinimum(), rect.yMinimum(), rect.xMaximum(), rect.yMaximum()),
                                map_crs.isValid(), map_crs.isValid() and map_crs.isGeographic())
        source = _given_crs(read_in, map_crs)
        if not source.isValid():
            raise ValueError("give the crs of the area: the map has none")
        guessed = bool(read_in) and not (authid or crs_of_wkt or "").strip()  # said, so that a wrong guess can be seen
        words = "the area given, read in degrees (EPSG:4326)" if guessed else "the area given"
        if repaired:  # said, so that a reading that is not what was meant can be seen
            words += ", its points read two by two (it had no comma between them)"
        return _checked(ResolvedArea(rules.GIVEN, words, rect, source))
    if kind == "box":
        west, south, east, north = value
        if not (-180 <= west <= east <= 180 and -90 <= south <= north <= 90):
            raise ValueError("a box is [west, south, east, north] in degrees; give a WKT with its CRS for another "
                             "system")
        from qgis.core import QgsRectangle
        return _checked(ResolvedArea(rules.GIVEN, "the box given", QgsRectangle(west, south, east, north),
                                     QgsCoordinateReferenceSystem("EPSG:4326")))
    if kind == "name":
        from .operations import resolve_layer
        layer = resolve_layer(value, project)
        if layer is None:
            raise ValueError(f"area {str(value)[:60]!r} is no layer of the project: for a place, call find_place first "
                             "and give its extent_wkt (or its box in degrees) as area")
        found = data_extent(layer)
        if found is None:
            raise ValueError(f"'{layer.name()}' has no extent to take here (a web service covers the world: cut it to "
                             "an area first, or give the area as a box or a WKT)")
        return _checked(ResolvedArea(rules.GIVEN, f"layer '{layer.name()}'", found[0], found[1]))
    if kind == "word" and value == rules.VIEW:
        rect, view_crs = view_extent()
        return _checked(ResolvedArea(rules.VIEW, "", rect, view_crs))
    found = project_extent(project) if kind != "word" or value == rules.PROJECT else None
    if found is not None:
        rect, target, layers = found
        return _checked(ResolvedArea(rules.PROJECT, f"{layers} layer(s)", rect, target))
    if kind == "word" and value == rules.PROJECT:
        raise ValueError("the project holds no data layer with an extent (a web service covers the world): give the "
                         "area")
    rect, view_crs = view_extent()
    return _checked(ResolvedArea(rules.VIEW, "", rect, view_crs))


def _checked(found: ResolvedArea) -> ResolvedArea:
    rect = found.rect
    # A point or a line has no area: the tool that needs one says so (``degrees``, ``rect_in``); only a rectangle that is
    # not made of numbers is refused here.
    if not all(math.isfinite(value) for value in (rect.xMinimum(), rect.yMinimum(), rect.xMaximum(), rect.yMaximum())):
        raise ValueError(f"{found.words} has no usable extent")
    return found


def preview() -> Tuple[str, str]:
    """``(kind, words)`` of the area a request that names none would take now; ``('', '')`` when there is none."""
    try:
        found = resolve()
    except ValueError:
        return "", ""
    return found.kind, found.words
