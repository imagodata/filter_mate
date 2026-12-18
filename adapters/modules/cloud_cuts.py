# -*- coding: utf-8 -*-
"""The points of a section of a point cloud, read in the background for the widget of a panel.

QGIS gives Python the points of a cloud through ``identify`` alone, a dict for each: a strip a few metres wide holds a
few thousand of them, read in a few hundredths of a second from a copy of the layer opened in the thread that reads it
(no statistics, no index made: ``point_cloud_footprint.open_point_cloud``). The copy holds no filter: a section shows
every point, those the panel does not keep in grey.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, NamedTuple, Optional, Sequence, Tuple

from qgis.core import QgsApplication, QgsDoubleRange, QgsGeometry, QgsRectangle, QgsTask
from qgis.PyQt.QtCore import QCoreApplication, QObject, pyqtSignal

from ...core.modules.cloud_cut import MOST_POINTS, Line, line, spacing

logger = logging.getLogger("FilterMate.Modules")

KEPT = 8  # sections held at once: a slider moved back finds the one it left
LOOSER = 4  # times a strip too full is read again, its points twice as far apart


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentWidgets", text)


class Cut(NamedTuple):
    """The points of a strip; arrays of numpy, one value a point."""

    along: Any  # metres from the west end
    heights: Any  # elevations, in the unit of the cloud
    codes: Any  # classes
    kept: Any  # whether the conditions asked keep each
    length: float  # of the strip, in metres
    thinned: bool  # not every point of the strip is here


def refusal(layer: Any) -> str:
    """Why no section of ``layer`` can be read, in the words of the user; "" when one can."""
    from ..qgis.coverage_layers.point_cloud_footprint import index_ready
    if layer.providerType() == "vpc":
        return _tr("“{0}” is a virtual point cloud, read tile by tile: open one of its tiles for a section.").format(
            layer.name())
    if not layer.isValid() or not index_ready(layer):
        return _tr("QGIS is still indexing “{0}”: its section comes once it is read.").format(layer.name())
    return ""


def box_of(layer: Any) -> Tuple[float, float, float, float]:
    """West, south, east, north of ``layer``."""
    extent = layer.extent()
    return extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum()


def crossed(layer: Any, zones: Sequence[str] = ()) -> Tuple[float, float, float, float]:
    """What a section of ``layer`` goes across: its box, or what the ``zones`` drawn for it hold of it (the polygons
    the panels keep, ``map_zone``): points beside them would be read to be left out. A zone that no longer meets the
    cloud (found again by its name, or cut by EXPLORING) is no part of it: the section crosses the cloud as if it was
    not there, its points grey."""
    from ...core.modules import map_zone
    box = box_of(layer)
    for wkt in zones:
        held = map_zone.box_of(wkt)
        if held is None:
            continue
        met = max(box[0], held[0]), max(box[1], held[1]), min(box[2], held[2]), min(box[3], held[3])
        if met[2] > met[0] and met[3] > met[1]:
            box = met
    return box


def units(layer: Any, north: Optional[float] = None) -> float:
    """The units of the coordinates of ``layer`` in a metre: from south to north, or from west to east at ``north``
    (a degree of longitude is shorter away from the equator)."""
    import math
    from ..qgis.coverage_layers.point_cloud_footprint import _units_per_metre
    per_metre = _units_per_metre(layer.crs())
    if north is not None and layer.crs().isGeographic():
        per_metre /= max(0.01, math.cos(math.radians(max(-89.0, min(89.0, north)))))
    return per_metre


def colors(layer: Any) -> Dict[int, str]:
    """The colour of each class: those the map draws them with when it draws the classes, else those QGIS gives them."""
    from qgis.core import QgsPointCloudClassifiedRenderer
    renderer, found = layer.renderer(), {}
    drawn = callable(getattr(renderer, "categories", None)) and renderer.attribute() == "Classification"
    try:
        for category in renderer.categories() if drawn else QgsPointCloudClassifiedRenderer.defaultCategories():
            found[int(category.value())] = category.color().name()
    except (AttributeError, RuntimeError, TypeError, ValueError):
        logger.debug("The colours of the classes of a cloud were not read", exc_info=True)
    return found


def _kept(points: Sequence[dict], asked: str) -> Any:
    """Which of ``points`` the conditions ``asked`` keep; all of them for none, or for one QGIS cannot read here."""
    import numpy as np
    from qgis.core import QgsExpression, QgsExpressionContext, QgsFeature, QgsField, QgsFields
    from ..qgis.coverage_layers.point_cloud_footprint import _number
    kept = np.ones(len(points), bool)
    expression = QgsExpression(asked) if asked and points else None
    if expression is None or expression.hasParserError():
        return kept
    names, fields = list(points[0]), QgsFields()
    for name in names:
        fields.append(QgsField(name))
    context = QgsExpressionContext()
    context.setFields(fields)
    expression.prepare(context)
    feature = QgsFeature(fields)
    for index, point in enumerate(points):
        feature.setAttributes([_number(point, name) for name in names])
        context.setFeature(feature)
        value = expression.evaluate(context)
        if expression.hasEvalError():
            return np.ones(len(points), bool)
        kept[index] = isinstance(value, (bool, int, float)) and bool(value)  # neither NULL nor a text
    return kept


def read(layer: Any, where: Line, half: float, per_metre: float, asked: str = "", most: int = MOST_POINTS,
         given_up: Any = None) -> Cut:
    """The points of ``layer`` within ``half`` (its units) of the line ``where``.

    Args:
        per_metre: The units of its coordinates in a metre, along the line.
        asked: The conditions of the panel on it, in the words of its filter.
        given_up: Says whether the read is no longer wanted, asked between two tries.
    """
    import numpy as np
    from ..qgis.point_cloud_layer_adapter import class_code
    strip = QgsGeometry.fromRect(QgsRectangle(where.west, where.north - half, where.east, where.north + half))
    apart, thinned, provider = spacing(where.length, 2 * half, most), False, layer.dataProvider()
    for _again in range(LOOSER):
        points = provider.identify(apart, strip, QgsDoubleRange(), 2 * most)
        if len(points) < 2 * most or given_up is not None and given_up():
            break
        # QGIS stops at the count asked, wherever it is in the strip: points further apart cover it whole
        apart, thinned = 2 * apart, True
    if len(points) > most:
        points, thinned = points[::-(-len(points) // most)], True
    count = len(points)
    along = np.fromiter(((point.get("X", where.west) - where.west) / per_metre for point in points), "float32", count)
    heights = np.fromiter((point.get("Z", 0.0) for point in points), "float32", count)
    codes = np.fromiter((class_code(point.get("Classification")) or 0 for point in points), "int16", count)
    return Cut(along, heights, codes, _kept(points, asked), where.length / per_metre, thinned)


Key = Tuple[str, str, Line, float, str]


class _CutTask(QgsTask):
    def __init__(self, key: Key, per_metre: float, done: Any) -> None:
        super().__init__(QCoreApplication.translate("RasterStatisticsTask", "FilterMate: section of a point cloud"),
                         QgsTask.Flag.CanCancel)
        self.key, self._per_metre, self._done = key, per_metre, done
        self.cut: Optional[Cut] = None

    def run(self) -> bool:
        try:
            from ..qgis.coverage_layers.point_cloud_footprint import index_ready, open_point_cloud
            source, provider, where, half, asked = self.key
            layer = open_point_cloud(source, "FilterMate section", provider)
            if not layer.isValid() or not index_ready(layer) or self.isCanceled():
                return False
            self.cut = read(layer, where, half, self._per_metre, asked, given_up=self.isCanceled)
            return not self.isCanceled()
        except Exception:  # noqa: BLE001 - whatever the provider raises: the widget says no section
            logger.warning("The section of a point cloud could not be read for a panel", exc_info=True)
            return False

    def finished(self, result: bool) -> None:
        self._done(self, result)


class CloudCuts(QObject):
    """The sections the widgets show, each read once in the background."""

    ready = pyqtSignal()

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._held: Dict[Key, Optional[Cut]] = {}
        self._tasks: Dict[Key, _CutTask] = {}
        self._asking: Dict[Any, Key] = {}  # who asks -> the last section it asked

    @staticmethod
    def where(layer: Any, at: float, box: Optional[Sequence[float]] = None) -> Optional[Line]:
        """The line of a section of ``layer`` at ``at``, across ``box`` (the layer whole for none)."""
        return line(box or box_of(layer), at)

    def _key(self, layer: Any, where: Line, width: float, asked: str) -> Key:
        return layer.source(), layer.providerType(), where, width * units(layer) / 2, asked

    def of(self, layer: Any, where: Line, width: float, asked: str = "", who: Any = None) -> Optional[Cut]:
        """The points within ``width`` metres across the line ``where``; None while they are read (``ready`` says when
        they are), or when they cannot be.

        Args:
            who: The card that asks: the section it asked before, still being read, is not read to the end (a handle
                on its way).
        """
        key = self._key(layer, where, width, asked)
        passed = self._asking.get(who)
        self._asking[who] = key
        if passed is not None and passed != key and passed not in self._asking.values():
            self._drop(passed)
        if key in self._held:
            self._held[key] = self._held.pop(key)  # the last one used goes last
            return self._held[key]
        if key not in self._tasks and not refusal(layer):
            task = self._tasks[key] = _CutTask(key, units(layer, where.north), self._finished)
            QgsApplication.taskManager().addTask(task)
        return None

    def reading(self, layer: Any, where: Line, width: float, asked: str = "") -> bool:
        return self._key(layer, where, width, asked) in self._tasks

    def _drop(self, key: Key) -> None:
        task = self._tasks.pop(key, None)
        if task is not None:
            try:
                task.cancel()
            except RuntimeError:  # over, and deleted by QGIS
                pass

    def forget(self) -> None:
        """Another project, or the files of its clouds changed."""
        self._held.clear()
        self._asking.clear()
        for key in list(self._tasks):
            self._drop(key)

    def _finished(self, task: _CutTask, result: bool) -> None:
        if self._tasks.get(task.key) is not task:
            return  # another place was asked meanwhile
        del self._tasks[task.key]
        self._held[task.key] = task.cut if result else None
        while len(self._held) > KEPT:
            self._held.pop(next(iter(self._held)))
        try:
            self.ready.emit()
        except RuntimeError:  # the dock went with the plugin while the points were read
            logger.debug("The section of a cloud was read for nobody")
