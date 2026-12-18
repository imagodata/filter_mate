# -*- coding: utf-8 -*-
"""
Point cloud layer adapter.

Reads a ``QgsPointCloudLayer`` into the pure domain summary and applies
subset strings through ``setSubsetString``. Every accessor is defensive:
a missing method, a failing statistics computation or a NaN bound never
propagates to the caller.
"""
import json
import logging
import math
import re
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

try:
    from ...filtermate_core.domain import point_cloud_attributes as pc_attributes
    from ...filtermate_core.domain.point_cloud_filter_criteria import (
        PointCloudAttributeSummary,
        PointCloudLayerSummary,
    )
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain import point_cloud_attributes as pc_attributes
    from filtermate_core.domain.point_cloud_filter_criteria import (
        PointCloudAttributeSummary,
        PointCloudLayerSummary,
    )

logger = logging.getLogger(__name__)

# Read first, in this order; the other attributes of the layer follow in layer order.
POINT_CLOUD_RANGE_ATTRIBUTES = (
    pc_attributes.Z, pc_attributes.INTENSITY, pc_attributes.RETURN_NUMBER,
    pc_attributes.NUMBER_OF_RETURNS, pc_attributes.GPS_TIME,
)

_CLASSIFICATION_ATTRIBUTE = pc_attributes.CLASSIFICATION


def _safe_call(obj: Any, name: str, default: Any = None) -> Any:
    """Call ``obj.<name>()`` and return ``default`` when it is missing or fails."""
    method = getattr(obj, name, None)
    if not callable(method):
        return default
    try:
        return method()
    except Exception:
        return default


def _to_int(value: Any, default: int = -1) -> int:
    """Coerce ``value`` to int, ``default`` when impossible (bools rejected)."""
    if value is None or isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def _to_float(value: Any) -> Optional[float]:
    """Coerce ``value`` to a finite float, None for NaN, infinities or garbage."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return number


def _layer_label(layer: Any) -> str:
    """Layer name for log lines."""
    return str(_safe_call(layer, 'name', '?') or '?')


def _read_attribute_names(layer: Any) -> Tuple[str, ...]:
    """Names of the attributes declared by the layer (``layer.attributes().attributes()``)."""
    collection = _safe_call(layer, 'attributes', None)
    if collection is None:
        return ()
    items = _safe_call(collection, 'attributes', None)
    if items is None:
        items = collection
    names: List[str] = []
    try:
        for attribute in items:
            name = _safe_call(attribute, 'name', None)
            if name:
                names.append(str(name))
    except Exception:
        return tuple(names)
    return tuple(names)


def sampled_class_counts(stats: Any, attribute: str = _CLASSIFICATION_ATTRIBUTE) -> Dict[int, int]:
    """``{code: points}`` of an attribute QGIS counts by value (Classification, ReturnNumber, NumberOfReturns,
    PointSourceId...) among the points it sampled; ``-1`` for a code whose count is unknown, empty when there is none
    (the statistics are not computed yet, another attribute).

    ``classesOf`` gives the codes alone (a list: read as a dictionary until 2026-12-17, it gave no class at all and the
    panel offered the standard ones). The counts are in the JSON of the statistics; ``singleClassCount`` came later.
    """
    try:
        codes = sorted({code for code in map(_to_int, stats.classesOf(attribute) or ()) if code >= 0})
    except Exception as exc:
        logger.debug(f"[PC] class statistics unreadable: {exc}")
        return {}
    if not codes:
        return {}
    try:
        counts = json.loads(bytes(stats.toStatisticsJson()))["stats"][attribute]["class-count"]
    except Exception as exc:
        logger.debug(f"[PC] points by class unreadable: {exc}")
        counts = {}
    return {code: _to_int(counts.get(str(code)), -1) for code in codes}


def class_counts(layer: Any, attribute: str = _CLASSIFICATION_ATTRIBUTE, stats: Any = None) -> Dict[int, int]:
    """:func:`sampled_class_counts`, the counts kept only when QGIS read the whole cloud; ``-1`` else.

    Of a large cloud QGIS reads about a million points, spread evenly over the ground: a class of a few points may be
    missing, and the counts cannot be brought to the whole. Measured on 7.4 million points: 1.9 million points of
    ground for 2.5, 44,500 points of wires for 18,400.
    """
    stats = stats if stats is not None else cloud_statistics(layer)
    if stats is None:
        return {}
    counts = sampled_class_counts(stats, attribute)
    total = _to_int(_safe_call(layer, 'pointCount', -1), -1)
    return counts if 0 < total <= _sampled_points(stats) else dict.fromkeys(counts, -1)


def _read_classes(layer: Any, stats: Any) -> Tuple[Tuple[int, int], ...]:
    """Classification codes of the layer with their points; ``-1`` when only the codes are known."""
    return tuple(sorted(class_counts(layer, stats=stats).items())) if stats is not None else ()


def _read_ranges(stats: Any, attributes: Tuple[str, ...]) -> Tuple[PointCloudAttributeSummary, ...]:
    """Min/max of the attributes present on the layer (the attribute conditions are built on them).

    The standard ones come first; X and Y are left out. Classification stays: the classes
    are counted by :func:`_read_classes`, but a condition on it needs its bounds.
    """
    if stats is None:
        return ()
    skipped = set(pc_attributes.NON_CONDITION_ATTRIBUTES)
    names = [name for name in POINT_CLOUD_RANGE_ATTRIBUTES if name in attributes]
    names += [name for name in attributes if name not in names and name not in skipped]
    ranges: List[PointCloudAttributeSummary] = []
    for name in names:
        minimum = maximum = None
        try:
            minimum = _to_float(stats.minimum(name))
        except Exception:
            minimum = None
        try:
            maximum = _to_float(stats.maximum(name))
        except Exception:
            maximum = None
        ranges.append(PointCloudAttributeSummary(name=name, minimum=minimum, maximum=maximum))
    return tuple(ranges)


def _sampled_points(stats: Any) -> int:
    """``stats.sampledPointsCount()`` or 0."""
    if stats is None:
        return 0
    return max(_to_int(_safe_call(stats, 'sampledPointsCount', 0), 0), 0)


# QGIS reads the nodes of a cloud until their points pass a million: a little less, unless it reads them with a filter.
_LEAST_SAMPLE = 800_000
_Key = Tuple[str, str, int]
_whole: Dict[_Key, Any] = {}  # statistics of a cloud read without a filter
_reading: Dict[_Key, "_WholeReading"] = {}
_failed: set = set()  # clouds read again in vain: the statistics QGIS gives are all there is
_through: set = set()  # (cloud, print of its statistics) seen under a filter: QGIS keeps them once it is taken back
_PATIENCE_MS = 300_000  # a reading not over by then is given up (a task canceled, a cloud out of reach)


def _cloud_key(layer: Any) -> _Key:
    return (str(_safe_call(layer, 'source', '') or ''), str(_safe_call(layer, 'providerType', '') or ''),
            _to_int(_safe_call(layer, 'pointCount', -1), -1))


def _calculated(layer: Any) -> bool:
    """Whether QGIS has read the statistics of the cloud."""
    state = _safe_call(layer, 'statisticsCalculationState', None)
    wanted = getattr(getattr(type(layer), 'PointCloudStatisticsCalculationState', None), 'Calculated', None)
    return wanted is not None and state == wanted


def _print_of(stats: Any) -> int:
    """Tells these statistics from those QGIS reads later (the classes edited since, another filter)."""
    try:
        return hash(bytes(stats.toStatisticsJson()))
    except Exception as exc:
        logger.debug(f"[PC] statistics without a text: {exc}")
        return _sampled_points(stats)


def _perhaps_filtered(layer: Any, stats: Any) -> bool:
    """Whether ``stats`` may tell of the points a filter kept only.

    A cloud of a project is opened with its filter, and QGIS reads its statistics through it, once: the other classes
    are not in them, also once the filter is taken back (3.28 to 4.4, 2026-12-17). No statistic says so: there are fewer
    points than the cloud has, and a filter now, or one when these same statistics were seen before (a wide filter
    leaves as many points as QGIS samples), or fewer than QGIS samples.
    """
    total, sampled = _to_int(_safe_call(layer, 'pointCount', -1), -1), _sampled_points(stats)
    if sampled >= total:
        return False
    seen = (_cloud_key(layer), _print_of(stats))
    if get_point_cloud_subset(layer):
        _through.add(seen)
        return True
    return sampled < min(total, _LEAST_SAMPLE) or seen in _through


def cloud_statistics(layer: Any) -> Any:
    """``layer.statistics()``, or those of the whole cloud when these may be read through a filter and the others are
    known (``StatisticsWatch`` reads them); None without any."""
    stats = _safe_call(layer, 'statistics', None)
    if stats is not None and _whole and _perhaps_filtered(layer, stats):
        return _whole.get(_cloud_key(layer), stats)
    return stats


class _WholeReading:
    """The statistics of a cloud, read by QGIS in the background from a second layer, without a filter."""

    def __init__(self, key: _Key) -> None:
        from qgis.core import QgsPointCloudLayer
        from qgis.PyQt.QtCore import QTimer
        options = QgsPointCloudLayer.LayerOptions()
        options.skipIndexGeneration = True
        for name, value in (("skipCrsValidation", True), ("loadDefaultStyle", False)):  # a layer nobody sees
            if hasattr(options, name):
                setattr(options, name, value)
        self._key, self.waiting = key, []
        self._layer = QgsPointCloudLayer(key[0], "whole", key[1], options)
        self._timer = QTimer()
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._look)
        self._patience = QTimer()
        self._patience.setSingleShot(True)
        self._patience.setInterval(_PATIENCE_MS)
        self._patience.timeout.connect(self._give_up)
        self._layer.statisticsCalculationStateChanged.connect(self._timer.start)  # not to Python: StatisticsWatch
        self._patience.start()
        if not self._layer.isValid() or _calculated(self._layer):
            self._timer.start()

    def _look(self) -> None:
        if self._layer.isValid() and not _calculated(self._layer):
            return
        if self._layer.isValid():
            _whole[self._key] = self._layer.statistics()
        else:
            _failed.add(self._key)
        self._end()

    def _give_up(self) -> None:
        logger.debug(f"[PC] the whole of '{self._key[0]}' was not read in time: its statistics stay those QGIS gives")
        _failed.add(self._key)
        self._end()

    def _end(self) -> None:
        if _reading.get(self._key) is self:
            del _reading[self._key]
        waiting, self.waiting = list(self.waiting), []
        try:
            for told in waiting:
                try:
                    told()
                except Exception as exc:  # one listener gone wrong: the others are told, the layer freed
                    logger.debug(f"[PC] a reader of the statistics failed: {exc}")
        finally:
            self.stop()

    def stop(self) -> None:
        self._timer.stop()
        self._patience.stop()
        try:
            self._layer.statisticsCalculationStateChanged.disconnect(self._timer.start)
        except (TypeError, RuntimeError):
            pass
        self._layer.deleteLater()  # its reading, if it is not over, ends with it


def _nobody() -> None:
    """Waits for a reading nobody watches (a widget refused until the cloud is read whole)."""


def _read_whole(layer: Any, told: Callable[[], None]) -> None:
    """Have the whole cloud read when the statistics of ``layer`` may be those of a filter; ``told`` once they are
    known. Those read without a filter are kept for a layer of the same cloud, the last ones."""
    if not _calculated(layer):
        return
    stats, key = _safe_call(layer, 'statistics', None), _cloud_key(layer)
    if stats is None:
        return
    if not _perhaps_filtered(layer, stats):
        _whole[key] = stats  # read again by QGIS (its data edited): these are the true ones now
        _failed.discard(key)
        return
    if key in _whole or key in _failed:
        return
    if key not in _reading:
        logger.debug(f"[PC] statistics read through a filter: the whole of '{_layer_label(layer)}' is read")
        try:
            _reading[key] = _WholeReading(key)
        except Exception as exc:  # the cloud cannot be opened twice: what QGIS gives will do
            logger.debug(f"[PC] the whole of '{_layer_label(layer)}' cannot be read: {exc}")
            _failed.add(key)
            return
    if told not in _reading[key].waiting:
        _reading[key].waiting.append(told)


def read_whole(layer: Any) -> bool:
    """Whether the statistics of ``layer`` are those of the whole cloud (or as near as QGIS gets: those it gives
    when the whole cannot be read). When they may be those of a filter, the whole cloud is read, once: False until
    then."""
    stats = _safe_call(layer, 'statistics', None)
    if stats is None or not _calculated(layer):
        return False
    key = _cloud_key(layer)
    if key in _whole or key in _failed or not _perhaps_filtered(layer, stats):
        return True
    _read_whole(layer, _nobody)
    return key in _whole or key in _failed


def _forget_reading(told: Callable[[], None]) -> None:
    for key, reading in list(_reading.items()):
        if told in reading.waiting:
            reading.waiting.remove(told)
            if not reading.waiting:
                _reading.pop(key).stop()


def stop_readings() -> None:
    """The plugin unloads: no hidden layer outlives it."""
    for reading in list(_reading.values()):
        reading.waiting = []
        reading.stop()
    _reading.clear()


def read_point_cloud_summary(layer: Any) -> PointCloudLayerSummary:
    """Build a :class:`PointCloudLayerSummary` from a ``QgsPointCloudLayer`` without ever raising."""
    layer_id = _safe_call(layer, 'id', '')
    layer_name = _safe_call(layer, 'name', '')
    provider = _safe_call(layer, 'providerType', '')
    point_count = _to_int(_safe_call(layer, 'pointCount', -1), -1)
    current_subset = _safe_call(layer, 'subsetString', '')
    attributes = _read_attribute_names(layer)
    stats = cloud_statistics(layer)
    classes = _read_classes(layer, stats)
    ranges = _read_ranges(stats, attributes)
    statistics_available = bool(classes) or _sampled_points(stats) > 0
    return PointCloudLayerSummary(
        layer_id=str(layer_id or ''),
        layer_name=str(layer_name or ''),
        provider=str(provider or ''),
        point_count=point_count,
        attributes=attributes,
        classes=classes,
        ranges=ranges,
        statistics_available=statistics_available,
        current_subset=str(current_subset or ''),
    )


class StatisticsWatch:
    """Calls ``slot()`` when QGIS changes the state of the statistics of a point cloud (it computes them in the
    background once the layer is open: until then only some attributes, often Z alone, have bounds).

    Python is never connected to ``statisticsCalculationStateChanged`` itself: PyQt 5 cannot convert its argument.
    QGIS 3.44 stopped there (an assertion of siplib), 3.28 raised in place of the call (2026-12-17). The signal starts
    a Qt timer, with nothing of Python in between, and the timer calls ``slot``.

    A cloud opened with a filter is read once more, whole (``cloud_statistics``), and ``slot`` called again.
    """

    def __init__(self, layer: Any, slot: Callable[[], None], parent: Any = None) -> None:
        from qgis.PyQt.QtCore import QTimer
        self._layer = layer
        self._timer = QTimer(parent) if parent is not None else QTimer()
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._changed)
        self._slot = slot
        layer.statisticsCalculationStateChanged.connect(self._timer.start)
        _read_whole(layer, self._told)  # read before anything watched them

    def _changed(self) -> None:
        _read_whole(self._layer, self._told)
        self._slot()

    def _told(self) -> None:
        self._slot()

    def stop(self) -> None:
        """No call any more; the layer may be gone already."""
        _forget_reading(self._told)
        try:
            self._layer.statisticsCalculationStateChanged.disconnect(self._timer.start)
        except (TypeError, RuntimeError, AttributeError):  # not connected / layer deleted
            pass
        try:
            self._timer.stop()
            self._timer.deleteLater()
        except RuntimeError:  # deleted with its parent
            pass


def apply_point_cloud_subset(layer: Any, subset_string: str) -> bool:
    """Apply ``subset_string`` (empty clears the filter) via ``setSubsetString``; False on failure."""
    subset = subset_string or ""
    label = _layer_label(layer)
    try:
        applied = bool(layer.setSubsetString(subset))
    except Exception as exc:
        logger.warning(f"[PC] setSubsetString failed on '{label}': {exc}")
        return False
    if not applied:
        logger.warning(f"[PC] subset rejected on '{label}': {subset!r}")
        return False
    try:
        layer.triggerRepaint()
    except Exception as exc:
        logger.debug(f"[PC] triggerRepaint failed on '{label}': {exc}")
    logger.info(f"[PC] subset applied on '{label}': {subset!r}")
    return True


def get_point_cloud_subset(layer: Any) -> str:
    """Current subset string of the layer, ``""`` when unavailable."""
    return str(_safe_call(layer, 'subsetString', '') or '')


def class_code(value: Any) -> int:
    """Classification code of an identified point: ``2``, ``"2"`` or ``"2 (Ground)"`` (identify tool); -1 otherwise."""
    if isinstance(value, str):
        match = re.match(r"\s*(\d+)", value)
        return int(match.group(1)) if match else -1
    return _to_int(value)


def dominant_class(points: Iterable[Any]) -> Optional[int]:
    """Most frequent classification code of identified points (lowest code on a tie), None without one."""
    counts: Dict[int, int] = {}
    for point in points or ():
        try:
            code = class_code(point.get(_CLASSIFICATION_ATTRIBUTE))
        except AttributeError:
            continue
        if code >= 0:
            counts[code] = counts.get(code, 0) + 1
    if not counts:
        return None
    return min(counts, key=lambda code: (-counts[code], code))


def attributes_at(layer: Any, canvas: Any, point: Any) -> Optional[Dict[str, Any]]:
    """Attributes of the first point drawn under ``point`` (canvas CRS), None without a point there.

    Same identify read as :func:`class_at` (the layer renderer: a filtered out point is not read).
    """
    try:
        from qgis.gui import QgsMapToolIdentify
        modes = getattr(QgsMapToolIdentify, 'IdentifyMode', QgsMapToolIdentify)
        pixel = canvas.getCoordinateTransform().transform(point)
        results = QgsMapToolIdentify(canvas).identify(round(pixel.x()), round(pixel.y()), [layer], modes.TopDownAll)
    except Exception as exc:
        logger.debug(f"[PC] points not identified on '{_layer_label(layer)}': {exc}")
        return None
    for result in results:
        attributes = getattr(result, 'mAttributes', None)
        if attributes:
            return dict(attributes)
    return None


def attribute_value(attributes: Optional[Dict[str, Any]], name: str) -> Optional[float]:
    """Numeric value of ``name`` in identified point attributes (registry spelling or alias), None when absent."""
    if not attributes:
        return None
    try:
        from ...filtermate_core.domain.point_cloud_attributes import canonical_attribute_name
    except ImportError:  # loaded outside the plugin package (unit tests)
        from filtermate_core.domain.point_cloud_attributes import canonical_attribute_name
    wanted = canonical_attribute_name(name) or str(name)
    for key, value in attributes.items():
        if key == name or canonical_attribute_name(key) == wanted:
            try:
                number = float(value)
            except (TypeError, ValueError):
                return None
            return number if number == number else None  # NaN
    return None


def may_have_classes(layer: Any) -> bool:
    """False only for a layer that lists its attributes without Classification (no class to pick)."""
    names = _read_attribute_names(layer)
    return not names or _CLASSIFICATION_ATTRIBUTE in names


def class_at(layer: Any, canvas: Any, point: Any) -> Optional[int]:
    """Classification of the points drawn under ``point`` (canvas CRS), within the identify search radius.

    Reads the points with the QGIS identify tool (the layer renderer, so a filtered out point is not
    picked) and keeps the class most of them have; None without a classified point there.
    """
    try:
        from qgis.gui import QgsMapToolIdentify
        modes = getattr(QgsMapToolIdentify, 'IdentifyMode', QgsMapToolIdentify)
        pixel = canvas.getCoordinateTransform().transform(point)
        results = QgsMapToolIdentify(canvas).identify(round(pixel.x()), round(pixel.y()), [layer], modes.TopDownAll)
    except Exception as exc:
        logger.debug(f"[PC] points not identified on '{_layer_label(layer)}': {exc}")
        return None
    return dominant_class(getattr(result, 'mAttributes', None) for result in results)
