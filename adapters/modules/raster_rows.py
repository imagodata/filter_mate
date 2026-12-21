# -*- coding: utf-8 -*-
"""What a range and a list of classes read on a raster.

A raster of one band (heights, a land cover) takes them as a layer with a field takes a range and a list: its band is
named ``@1``. Its figures are those of the raster the user opened, whatever filters it now: pixels, read once in the
background (``RasterReadings``), at most a million of them. What these widgets choose goes into the selection
FilterMate keeps of a raster (``layer_filter``).
"""
from __future__ import annotations

import logging
from functools import lru_cache
from typing import Any, Dict, List, NamedTuple, Optional, Sequence, Tuple

from qgis.core import QgsApplication, QgsField, QgsFields, QgsGeometry, QgsRasterLayer, QgsTask
from qgis.PyQt.QtCore import QCoreApplication, QObject, QVariant, pyqtSignal

from ...core.modules import raster_filter
from ...core.modules.errors import WidgetError
from ...core.modules.clicked_object import CLICKED_OBJECT
from ...core.modules.similar_objects import SIMILAR_OBJECTS
from ...core.modules.widget_types import MAX_VALUES, PICTURE_KINDS, PIXELS, RANGE, VALUES, ZONE_VALUES
from ..qgis.point_cloud_capability import is_raster_layer as is_raster  # noqa: F401 - raster_rows.is_raster

try:
    from ...filtermate_core.domain.layer_kind import LayerKind
    from ...filtermate_core.domain.source_capability import classify
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.layer_kind import LayerKind
    from filtermate_core.domain.source_capability import classify

logger = logging.getLogger("FilterMate.Modules")

MOST_PIXELS = 1_000_000  # read for the figures of a raster: a larger one is sampled, and its areas are said about
KEPT, LEAST_KEPT = 24, 8  # readings held at once, 12 MB each at most
MOST_BYTES = 96_000_000  # beyond the least of them


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentWidgets", text)


def base_of(layer: Any) -> Tuple[str, str]:
    """``(source, provider)`` of the raster the user opened, whatever filters it now."""
    from ..qgis.coverage_layers.snapshots import take_snapshot
    held = take_snapshot(layer, LayerKind.RASTER)
    return held.base_source, held.base_provider


def _base_layer(layer: Any) -> Optional[QgsRasterLayer]:
    """``layer``, or the raster under it opened again while a filter is in its place (its bands, its extent and the
    kind of its numbers are those of the filter); None when it cannot be."""
    base = base_of(layer)
    return layer if base == (layer.source(), layer.providerType()) else opened(*base)


def value_under(layer: Any, point: Any, crs: Any, context: Any, base: Any = None) -> Optional[Tuple[float, Any]]:
    """``(value, the point in the CRS of the raster)`` of the raster the user opened under ``point``, given in ``crs``:
    a pixel its filter hides says its value too. None beside it, or where it holds no value.

    Args:
        context: The project, or its transform context.
        base: The raster under its filter, when the caller keeps it open.
    """
    from qgis.core import QgsCoordinateTransform, QgsCsException
    if crs != layer.crs():
        try:
            point = QgsCoordinateTransform(crs, layer.crs(), context).transform(point)
        except QgsCsException:
            return None
    base = base if base is not None else _base_layer(layer)
    if base is None or not base.extent().contains(point):
        return None
    value, known = base.dataProvider().sample(point, 1)
    return (value, point) if known and value == value else None


def _bands(layer: Any) -> Tuple[int, bool]:
    """``(how many, whether the first holds whole numbers)``, of the raster the user opened."""
    base = base_of(layer)
    return _bands_of(layer) if base == (layer.source(), layer.providerType()) else _bands_under(*base)


def whole_numbers(layer: Any) -> bool:
    return _bands(layer)[1]


@lru_cache(maxsize=64)
def _bands_under(source: str, provider: str) -> Tuple[int, bool]:
    under = opened(source, provider)
    return _bands_of(under) if under is not None else (0, False)


def _bands_of(layer: Any) -> Tuple[int, bool]:
    from ..qgis.coverage_layers.raster_adapter import _data_type_name
    kind = _data_type_name(layer.dataProvider().sourceDataType(1))
    return layer.bandCount(), kind == "Byte" or "Int" in kind and not kind.startswith("C")


def refusal(layer: Any, kind: str = "") -> str:
    """Why no widget filters ``layer``, in the words of the user; "" when one can. A widget that reads a picture
    (``PICTURE_KINDS``: an orthophoto) takes one of several bands."""
    from ..qgis.coverage_layers.raster_materialization import raster_reads_remotely
    source, provider = base_of(layer)
    capability = classify(provider, source, is_raster=True)
    if not capability.has_raw_values:
        return _tr("“{0}” is a picture drawn by a service: it has no value to filter.").format(layer.name())
    if raster_reads_remotely(provider, source):
        return _tr("“{0}” is read through the network: make a local copy of it to filter it in a panel.").format(
            layer.name())
    count = _bands(layer)[0]
    if not count:
        return _tr("The file of “{0}” cannot be read.").format(layer.name())
    if not layer.crs().isValid():  # QGIS makes no virtual raster without one
        return _tr("“{0}” has no coordinate system: give it one in QGIS to filter it.").format(layer.name())
    if count != 1 and kind not in PICTURE_KINDS:
        return _tr("“{0}” has {1} bands: a panel filters a raster of one band (heights, a land cover). EXPLORING "
                   "filters this one.").format(layer.name(), count)
    return ""


def classes(layer: Any) -> List[Tuple[int, str, str]]:
    """``(code, name, colour)`` of the classes the legend of ``layer`` gives its values."""
    from ..qgis.coverage_layers.raster_adapter import _renderer_classes
    return [(int(value), name, color) for value, name, color in _renderer_classes(layer) if float(value).is_integer()]


def names(layer: Any, kind: str = "") -> List[str]:
    """The band of ``layer`` a widget of this kind can read, named as its conditions name it."""
    if kind in PICTURE_KINDS or refusal(layer) or kind == VALUES and not classes(layer) \
            or kind == ZONE_VALUES and classes(layer):
        return []  # a picture is read as it is drawn: no band of it
    return [raster_filter.band_field(1)]


def fields(layer: Any, kind: str = "") -> QgsFields:
    """``names`` as fields, for the field picker of QGIS."""
    found = QgsFields()
    for name in names(layer, kind):
        found.append(QgsField(name, QVariant.Int if _bands(layer)[1] else QVariant.Double))
    return found


def kind_for(layer: Any) -> str:
    """The widget that suits ``layer``: the list of the classes of its legend, else a range; the object clicked in an
    orthophoto."""
    if refusal(layer) and not refusal(layer, CLICKED_OBJECT):
        return CLICKED_OBJECT
    return VALUES if classes(layer) else RANGE


def title(layer: Any, kind: str) -> str:
    """The name of a widget that is given none."""
    if kind == CLICKED_OBJECT:
        return _tr("Clicked object")
    if kind == SIMILAR_OBJECTS:
        return _tr("Similar objects")
    return _tr("Classes") if kind == VALUES else _tr("Values of the zone") if kind == ZONE_VALUES else _tr("Values")


def options(layer: Any, kind: str, field: str) -> Dict[str, Any]:
    """What ``kind`` is made from on a raster (``widget_types.make_range``, ``make_values``).

    Raises:
        WidgetError: In the words of the user: another kind, a raster no widget filters, no value in it.
    """
    # A raster of one band is filtered by its values: the clicked object is of a photo, of several (as the form offers)
    if kind not in (RANGE, VALUES, ZONE_VALUES) + PICTURE_KINDS or kind in PICTURE_KINDS and not refusal(layer):
        raise WidgetError(_tr("A raster takes a range, a list of classes or the values of a zone: it has no features "
                              "to count nor to draw."))
    refused = refusal(layer, kind)
    if refused:
        raise WidgetError(refused)
    if kind in PICTURE_KINDS:
        return {}
    if raster_filter.band_of(field or raster_filter.band_field(1)) != 1:
        raise WidgetError(_tr("“{0}” has one band, “@1”.").format(layer.name()))
    if kind == ZONE_VALUES:
        if classes(layer):
            raise WidgetError(_tr("The values of “{0}” are codes: the list of its classes gives their areas.").format(
                layer.name()))
        return {}
    if kind == VALUES:
        found = classes(layer)
        if not found:
            raise WidgetError(_tr("The legend of “{0}” names no classes: a range filters its values.").format(
                layer.name()))
        if len(found) > MAX_VALUES:
            raise WidgetError(_tr("The legend of “{0}” has more than {1} classes: a range filters its values.").format(
                layer.name(), MAX_VALUES))
        return dict(values=[code for code, _name, _color in found], coding=PIXELS,
                    labels={str(code): name for code, name, _color in found})
    low, high = _ends(layer)
    if low is None or high is None:
        raise WidgetError(_tr("No value could be read in “{0}”.").format(layer.name()))
    return dict(minimum=low, maximum=high, integer=_bands(layer)[1] and low.is_integer() and high.is_integer())


def _ends(layer: Any) -> Tuple[Optional[float], Optional[float]]:
    """The least and the greatest value of the raster the user opened, as EXPLORING estimates them."""
    from ..qgis.coverage_layers.raster_adapter import band_range
    base = _base_layer(layer)
    return band_range(base, 1)[:2] if base is not None else (None, None)


def opened(source: str, provider: str) -> Optional[QgsRasterLayer]:
    layer = QgsRasterLayer(source, "FilterMate panel", provider)
    return layer if layer.isValid() else None


def value_colors(layer: Any, values: Sequence[Any]) -> Dict[Any, Optional[str]]:
    """``{class: colour}`` of the legend."""
    known = {code: color for code, _name, color in classes(layer)}
    return {value: known[value] for value in values if value in known}


def bin_colors(layer: Any, bins: Sequence[Tuple[float, float]]) -> Optional[List[Optional[str]]]:
    """The colours the map draws the middle of each bin with (a colour ramp); None for a raster drawn in greys, whose
    bars are of the colour of the widget."""
    try:
        renderer = layer.renderer()
        if renderer is None or renderer.type() != "singlebandpseudocolor":
            return None
        ramp = renderer.shader().rasterShaderFunction()
        found: List[Optional[str]] = []
        for low, high in bins:
            shown, red, green, blue, alpha = ramp.shade((low + high) / 2)
            found.append(f"#{red:02x}{green:02x}{blue:02x}" if shown and alpha > 25 else None)
        return found
    except (AttributeError, RuntimeError, TypeError, ValueError):
        logger.debug("The colour ramp of a raster could not be read", exc_info=True)
        return None


class Reading(NamedTuple):
    """The pixels of a raster that hold a value, sorted, and what each stands for on the ground."""

    values: Any  # a sorted numpy array
    pixel: Optional[float]  # square metres; None when the raster has no place on the Earth
    sampled: bool  # not every pixel was read: an area is said about
    slopes: Any = None  # in degrees, beside ``values`` in the same order, NaN at the edge of the data
    unit: str = ""  # that of the values, where the file says it

    def area(self, count: int) -> Optional[float]:
        return None if self.pixel is None else count * self.pixel


def _unit(source: str, provider: str) -> str:
    """The unit the file gives its values, short: « m »."""
    if provider != "gdal":
        return ""
    from osgeo import gdal
    try:
        data = gdal.Open(source)
        found = (data.GetRasterBand(1).GetUnitType() or "").strip() if data is not None else ""
    except RuntimeError:  # with the exceptions of GDAL on
        return ""
    return "m" if found.lower() in ("metre", "metres", "meter", "meters") else found if len(found) <= 8 else ""


def _read(layer: Any, zones: Sequence[str], pixel: Optional[float]) -> Reading:
    """The pixels of ``layer`` whose centre is in every one of ``zones`` (none: all of them), and their slopes."""
    import numpy as np
    from ..qgis.coverage_layers import zoned_selection as zoned
    from ..qgis.coverage_layers.raster_adapter import (
        RasterDerivative, _grid_for, crs_kind, derived_array, read_band_array,
    )
    cells, shape = zoned.Window(layer.extent(), layer.width(), layer.height()), None
    if zones:
        shape = zoned.crossed(zones)
        cells = zoned.window(*cells, shape)
    if cells is None:
        return Reading(np.empty(0), pixel, False, np.empty(0))
    width, height = _grid_for(*cells, MOST_PIXELS)
    around, left, top = zoned.grown(zoned.Window(cells.extent, width, height), layer.extent())
    array = read_band_array(layer.dataProvider(), 1, around.extent, around.width, around.height)
    slopes = derived_array(array, RasterDerivative.SLOPE_DEGREES, around.extent, crs_kind(layer.crs()))
    inner = (slice(top, top + height), slice(left, left + width))
    array, slopes = array[inner], slopes[inner]
    kept = np.isfinite(array)
    if shape is not None:
        kept &= zoned.inside(shape, zoned.Window(cells.extent, width, height))
    order = np.argsort(array[kept], kind="stable")
    part = cells.width * cells.height / (width * height)
    return Reading(array[kept][order], None if pixel is None else pixel * part, part > 1,
                   slopes[kept][order].astype("float32"))


class _ReadTask(QgsTask):
    """The pixels of a raster, opened again in the thread that reads them."""

    def __init__(self, key: Tuple[str, str, Tuple[str, ...]], pixel: Optional[float], done: Any) -> None:
        super().__init__(QCoreApplication.translate("RasterStatisticsTask", "FilterMate: raster statistics"),
                         QgsTask.Flag.CanCancel)
        self.key, self._done = key, done
        self._pixel, self.reading = pixel, None

    def run(self) -> bool:
        try:
            source, provider, zones = self.key
            layer = opened(source, provider)
            if layer is None or self.isCanceled():
                return False
            self.reading = _read(layer, zones, self._pixel)._replace(unit=_unit(source, provider))
            return not self.isCanceled()
        except Exception:  # noqa: BLE001 - whatever the provider raises: the widget stays without bars
            logger.warning("The pixels of a raster could not be read for a panel", exc_info=True)
            return False

    def finished(self, result: bool) -> None:
        self._done(self, result)


def pixel_area(layer: Any, zones: Sequence[str] = ()) -> Optional[float]:
    """The square metres of a pixel of ``layer``, in its middle or in that of ``zones``; None without a CRS."""
    from qgis.core import QgsRectangle
    from ..qgis.coverage_layers.segmentation import ground_area
    extent = layer.extent()
    if not layer.crs().isValid() or not layer.width() or not layer.height():
        return None
    wide, high = extent.width() / layer.width(), extent.height() / layer.height()
    middle = extent.center()
    if zones:
        from ..qgis.coverage_layers.zoned_selection import crossed
        drawn = crossed(zones)
        middle = drawn.boundingBox().center() if not drawn.isEmpty() else middle
    cell = QgsRectangle(middle.x() - wide / 2, middle.y() - high / 2, middle.x() + wide / 2, middle.y() + high / 2)
    area = ground_area(QgsGeometry.fromRect(cell), layer.crs())
    return area if area and area > 0 else None


class RasterReadings(QObject):
    """The pixels of the rasters the widgets read, and those of each zone drawn, read once in the background."""

    ready = pyqtSignal()

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._held: Dict[Tuple[str, str, Tuple[str, ...]], Optional[Reading]] = {}
        self._tasks: Dict[Tuple[str, str, Tuple[str, ...]], _ReadTask] = {}

    def of(self, layer: Any, zones: Sequence[str] = ()) -> Optional[Reading]:
        """The pixels of ``layer`` as the user opened it, in ``zones`` alone when there are; None while they are read
        (``ready`` says when they are), or when they cannot be."""
        key = (*base_of(layer), tuple(zones))
        if key in self._held:
            self._held[key] = self._held.pop(key)  # the last one used goes last
            return self._held[key]
        if key not in self._tasks and not refusal(layer):
            task = self._tasks[key] = _ReadTask(key, pixel_area(_base_layer(layer) or layer, zones), self._finished)
            QgsApplication.taskManager().addTask(task)
        return None

    def reading(self, layer: Any, zones: Sequence[str] = ()) -> bool:
        """Whether they are being read now."""
        return (*base_of(layer), tuple(zones)) in self._tasks

    def forget(self, layer: Any = None) -> None:
        """The file of ``layer`` changed; None: another project."""
        base = base_of(layer) if layer is not None else None
        for key in [key for key in {**self._held, **self._tasks} if base is None or key[:2] == base]:
            self._held.pop(key, None)
            task = self._tasks.pop(key, None)
            if task is not None:
                try:
                    task.cancel()
                except RuntimeError:  # over, and deleted by QGIS
                    pass

    def _finished(self, task: _ReadTask, result: bool) -> None:
        if self._tasks.get(task.key) is not task:
            return  # forgotten meanwhile
        del self._tasks[task.key]
        self._held[task.key] = task.reading if result else None
        while len(self._held) > KEPT or len(self._held) > LEAST_KEPT and self._bytes() > MOST_BYTES:
            self._held.pop(next(iter(self._held)))
        try:
            self.ready.emit()
        except RuntimeError:  # the dock went with the plugin while the pixels were read
            logger.debug("The pixels of a raster were read for nobody")

    def _bytes(self) -> int:
        return sum(reading.values.nbytes + reading.slopes.nbytes for reading in self._held.values() if reading is not None)
