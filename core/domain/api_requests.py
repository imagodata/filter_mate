# -*- coding: utf-8 -*-
"""
API requests - parameters shared by the public Python API, the Processing
algorithms and the REST API of FilterMate 5.

The three entry points accept the same plain values (numbers, strings, lists)
and turn them into domain objects here, so a model, a script and an HTTP call
build exactly the same selection:

* :func:`parse_class_codes` - ``"3, 4,5"`` or ``[3, 4, 5]`` -> ``frozenset``;
* :func:`raster_selection_from_values` - band, mode and bounds -> :class:`RasterSelection`;
* :func:`point_cloud_criteria_from_values` - classes, Z / intensity ranges,
  return number and expression -> :class:`PointCloudFilterCriteria`;
* :func:`relation_numbers` - buffer and minimum coverage, finite and in range;
* :class:`OperationReport` - outcome of an operation on several layers.

This is a PURE PYTHON module with NO QGIS dependencies.
"""
import math
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple, Union

try:
    from ...filtermate_core.domain.cross_filter import COMBINE_OPERATORS, PREDICATE_METHODS
    from ...filtermate_core.domain.filter_options import PREDICATE_LABELS
    from ...filtermate_core.domain.point_cloud_filter_criteria import AttributeRange, PointCloudFilterCriteria
    from ...filtermate_core.domain.raster_filter_criteria import RasterDerivative, RasterSelection, RasterSelectionMode
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.cross_filter import COMBINE_OPERATORS, PREDICATE_METHODS
    from filtermate_core.domain.filter_options import PREDICATE_LABELS
    from filtermate_core.domain.point_cloud_filter_criteria import AttributeRange, PointCloudFilterCriteria
    from filtermate_core.domain.raster_filter_criteria import RasterDerivative, RasterSelection, RasterSelectionMode

# Predicate labels of the FILTERING tab, in the order of the Processing enum (BBOX last): the catalog's.
PREDICATES: Tuple[str, ...] = PREDICATE_LABELS

# Combine operators in the order of the Processing enum (None = replace).
OPERATORS: Tuple[Optional[str], ...] = (None, "AND", "OR", "AND NOT")

RASTER_SELECTION_MODES: Tuple[str, ...] = tuple(mode.value for mode in RasterSelectionMode)
RASTER_DERIVATIVES: Tuple[str, ...] = tuple(item.value for item in RasterDerivative)

# Export formats per layer kind: label -> (driver / writer format, file extension).
VECTOR_EXPORT_FORMATS: Dict[str, Tuple[str, str]] = {
    "GPKG": ("GPKG", ".gpkg"),
    "GeoJSON": ("GeoJSON", ".geojson"),
    "ESRI Shapefile": ("ESRI Shapefile", ".shp"),
    "FlatGeobuf": ("FlatGeobuf", ".fgb"),
    "CSV": ("CSV", ".csv"),
    "KML": ("LIBKML", ".kml"),
    "XLSX": ("XLSX", ".xlsx"),
    "GeoParquet": ("Parquet", ".parquet"),
}
# Formats whose GDAL driver a QGIS may lack: the drivers tried, in order. None there: the export is refused.
OPTIONAL_VECTOR_DRIVERS: Dict[str, Tuple[str, ...]] = {
    "KML": ("LIBKML", "KML"),
    "XLSX": ("XLSX",),
    "GeoParquet": ("Parquet",),
}
# Style files written beside the exported files; none for a spreadsheet (CSV, XLSX).
STYLE_EXPORT_FORMATS: Tuple[str, ...] = ("none", "qml", "sld")
RASTER_EXPORT_FORMATS: Tuple[str, ...] = ("COG", "GTiff")
POINT_CLOUD_EXPORT_FORMATS: Tuple[str, ...] = ("LAZ", "COPC", "LAS", "GPKG", "CSV")

# Largest buffer accepted, in layer units (metres for a geographic CRS): 10 000 km.
MAX_BUFFER = 1e7


def _finite(value, label: str) -> float:
    """``value`` as a float; ValueError when it is not a number, NaN or infinite."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be a number, got {value!r}") from None
    if not math.isfinite(number):
        raise ValueError(f"{label} must be a finite number, got {value!r}")
    return number


def relation_numbers(buffer, coverage_min) -> Tuple[float, float]:
    """Buffer and minimum coverage of a cross filter, checked.

    NaN slips through every comparison and an infinite buffer covers
    everything: both are refused, like values out of range.

    Returns:
        ``(buffer, coverage_min)`` as floats (None counts as 0).

    Raises:
        ValueError: When a value is not finite, the buffer is beyond
            :data:`MAX_BUFFER` or the coverage outside 0-100 %.
    """
    buffer = _finite(buffer or 0.0, "buffer")
    coverage = _finite(coverage_min or 0.0, "coverage_min")
    if abs(buffer) > MAX_BUFFER:
        raise ValueError(f"buffer must be between {-MAX_BUFFER:g} and {MAX_BUFFER:g}, got {buffer:g}")
    if not 0.0 <= coverage <= 100.0:
        raise ValueError(f"coverage_min must be between 0 and 100, got {coverage:g}")
    return buffer, coverage


def parse_class_codes(value: Union[None, str, int, Iterable]) -> frozenset:
    """Class codes from a comma / space separated string or an iterable.

    Args:
        value: ``"3, 4 5"``, ``"6"``, ``6``, ``[3, 4]`` or None.

    Returns:
        A frozenset of ints (empty when ``value`` is empty).

    Raises:
        ValueError: When an item is not an integer.
    """
    if value is None:
        return frozenset()
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        items: Sequence = [value]
    elif isinstance(value, str):
        items = [item for item in value.replace(";", ",").replace(" ", ",").split(",") if item.strip()]
    else:
        items = list(value)
    codes = set()
    for item in items:
        try:
            number = float(item)
        except (TypeError, ValueError):
            raise ValueError(f"class code must be an integer, got {item!r}") from None
        if not math.isfinite(number) or number != int(number):
            raise ValueError(f"class code must be an integer, got {item!r}")
        codes.add(int(number))
    return frozenset(codes)


def normalize_operator(value: Union[None, str, int]) -> Optional[str]:
    """Combine operator from a label (``"AND NOT"``), a Processing enum index or None.

    ``"replace"``, ``""`` and None mean: replace the previous filter.

    Raises:
        ValueError: On an unknown label or index.
    """
    if value is None:
        return None
    if isinstance(value, int) and not isinstance(value, bool):
        if 0 <= value < len(OPERATORS):
            return OPERATORS[value]
        raise ValueError(f"operator index out of range: {value}")
    text = " ".join(str(value).strip().upper().split())
    if text in ("", "REPLACE", "NONE"):
        return None
    if text in COMBINE_OPERATORS:
        return text
    raise ValueError(f"unknown operator {value!r}, expected one of {', '.join(COMBINE_OPERATORS)} or replace")


def normalize_predicates(values: Union[None, str, Iterable]) -> Tuple[str, ...]:
    """Predicate labels from labels, lower-case method names or enum indexes.

    Returns:
        A tuple of FILTERING labels, ``("Intersect",)`` when empty.

    Raises:
        ValueError: On an unknown predicate.
    """
    if values is None or values == "":
        return ("Intersect",)
    if isinstance(values, (str, int)):
        values = [values]
    methods_to_label = {}
    for label in PREDICATES:
        methods_to_label.setdefault(PREDICATE_METHODS[label], label)
        methods_to_label.setdefault(label.lower(), label)
    labels: List[str] = []
    for value in values:
        if isinstance(value, int) and not isinstance(value, bool):
            if not 0 <= value < len(PREDICATES):
                raise ValueError(f"predicate index out of range: {value}")
            label = PREDICATES[value]
        elif value in PREDICATES:
            label = value
        elif isinstance(value, str) and value.strip().lower() in methods_to_label:
            label = methods_to_label[value.strip().lower()]
        else:
            raise ValueError(f"unknown predicate {value!r}, expected one of {', '.join(PREDICATES)}")
        if label not in labels:
            labels.append(label)
    return tuple(labels) or ("Intersect",)


# Objects drawn on a raster (``segments``), as the panel keeps them: polygons, WKT, in the CRS of the raster.
SEGMENTS_MAX_COUNT = 10000
SEGMENT_MAX_LENGTH = 2_000_000  # characters of one WKT
SEGMENTS_MAX_LENGTH = 50_000_000  # characters of all of them


def segments_from_values(segments: Union[None, str, Iterable]) -> tuple:
    """The WKT polygons of a ``segments`` value, checked; an empty tuple for none.

    A segment is a ``POLYGON`` or ``MULTIPOLYGON`` in the CRS of the raster source. The text is
    only checked here (pure Python); an unreadable polygon is skipped, and reported, by the job.

    Raises:
        ValueError: For a value that is not a list of polygon WKT, or too many or too long ones.
    """
    if segments is None or segments == "":
        return ()
    if isinstance(segments, str):
        segments = [segments]
    try:
        items = list(segments)
    except TypeError:
        raise ValueError("segments must be a list of WKT polygons") from None
    if len(items) > SEGMENTS_MAX_COUNT:
        raise ValueError(f"at most {SEGMENTS_MAX_COUNT} segments, got {len(items)}")
    kept, total = [], 0
    for item in items:
        if not isinstance(item, str):
            raise ValueError(f"a segment must be a WKT text, got {type(item).__name__}")
        text = item.strip()
        if not text.upper().startswith(("POLYGON", "MULTIPOLYGON")):
            raise ValueError(f"a segment must be a POLYGON or MULTIPOLYGON WKT, got {text[:30]!r}")
        if len(text) > SEGMENT_MAX_LENGTH:
            raise ValueError(f"a segment is longer than {SEGMENT_MAX_LENGTH} characters")
        total += len(text)
        if total > SEGMENTS_MAX_LENGTH:
            raise ValueError(f"the segments are longer than {SEGMENTS_MAX_LENGTH} characters in all")
        if text not in kept:
            kept.append(text)
    return tuple(kept)


def raster_selection_from_values(band: int = 1, mode: Union[str, int, RasterSelectionMode] = "range",
                                 minimum: Optional[float] = None, maximum: Optional[float] = None,
                                 classes: Union[None, str, Iterable] = None,
                                 expression: str = "",
                                 derivative: Union[None, str, int, RasterDerivative] = "value",
                                 segments: Union[None, str, Iterable] = None) -> RasterSelection:
    """Build the pixels selection of a raster source.

    Args:
        band: 1-based band number.
        mode: ``"range"``, ``"classes"``, ``"expression"``, a :class:`RasterSelectionMode`
            or its index in :data:`RASTER_SELECTION_MODES`.
        minimum: Lower bound of a range (inclusive), None = unbounded.
        maximum: Upper bound of a range (inclusive), None = unbounded.
        classes: Pixel values kept in ``classes`` mode.
        expression: Raster calculator expression (``"mnt@1" > 1200``) in ``expression`` mode.
        derivative: Quantity the ``range`` applies to: ``"value"`` (default), ``"slope_degrees"``,
            ``"slope_percent"``, ``"aspect"``, ``"hillshade"``, ``"roughness"`` (the band is read as a
            DTM), a :class:`RasterDerivative` or its index in :data:`RASTER_DERIVATIVES`.
        segments: Objects drawn on the raster (the SAM targets of the panel): WKT polygons in the CRS
            of the raster. The selection is then these polygons, and ``mode`` and its values must stay
            unset (:func:`segments_from_values`).

    Raises:
        ValueError: When the selection would keep nothing meaningful.
    """
    drawn = segments_from_values(segments)
    if drawn:
        if minimum is not None or maximum is not None or (classes not in (None, "", [], (), frozenset())) \
                or (expression or "").strip() or _derivative_of(derivative) is not RasterDerivative.VALUE:
            raise ValueError("segments are a selection of their own: leave the range, classes, expression "
                             "and derivative unset")
        if isinstance(band, bool) or float(band) != int(float(band)) or int(float(band)) < 1:
            raise ValueError(f"band must be a positive integer, got {band!r}")
        return RasterSelection(band=int(float(band)), segments=drawn)
    if isinstance(mode, RasterSelectionMode):
        selection_mode = mode
    elif isinstance(mode, int) and not isinstance(mode, bool):
        if not 0 <= mode < len(RASTER_SELECTION_MODES):
            raise ValueError(f"raster selection mode index out of range: {mode}")
        selection_mode = RasterSelectionMode(RASTER_SELECTION_MODES[mode])
    else:
        try:
            selection_mode = RasterSelectionMode(str(mode).strip().lower())
        except ValueError:
            raise ValueError(f"unknown raster selection mode {mode!r}, expected one of "
                             f"{', '.join(RASTER_SELECTION_MODES)}") from None
    if selection_mode is RasterSelectionMode.RANGE and minimum is None and maximum is None:
        raise ValueError("a raster range needs a minimum, a maximum or both")
    for bound in (minimum, maximum):
        if bound is not None and not math.isfinite(float(bound)):
            raise ValueError(f"raster bounds must be finite numbers, got {bound!r}")
    if isinstance(band, bool) or float(band) != int(float(band)):
        raise ValueError(f"band must be an integer, got {band!r}")
    codes = parse_class_codes(classes) if selection_mode is RasterSelectionMode.CLASSES else frozenset()
    if selection_mode is RasterSelectionMode.CLASSES and not codes:
        raise ValueError("a raster classes selection needs at least one class value")
    expression = (expression or "").strip()
    if selection_mode is RasterSelectionMode.EXPRESSION and not expression:
        raise ValueError("a raster expression selection needs an expression")
    chosen = _derivative_of(derivative)
    if chosen.is_terrain and selection_mode is not RasterSelectionMode.RANGE:
        raise ValueError(f"the {chosen.value} derivative only works with the range mode")
    return RasterSelection(band=int(band), mode=selection_mode, derivative=chosen,
                           minimum=None if minimum is None else float(minimum),
                           maximum=None if maximum is None else float(maximum),
                           classes=codes if selection_mode is RasterSelectionMode.CLASSES else frozenset(),
                           expression=expression if selection_mode is RasterSelectionMode.EXPRESSION else "")


def _derivative_of(value: Union[None, str, int, RasterDerivative]) -> RasterDerivative:
    if value is None or value == "":
        return RasterDerivative.VALUE
    if isinstance(value, RasterDerivative):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        if not 0 <= value < len(RASTER_DERIVATIVES):
            raise ValueError(f"raster derivative index out of range: {value}")
        return RasterDerivative(RASTER_DERIVATIVES[value])
    try:
        return RasterDerivative(str(value).strip().lower())
    except ValueError:
        raise ValueError(f"unknown raster derivative {value!r}, expected one of "
                         f"{', '.join(RASTER_DERIVATIVES)}") from None


def point_cloud_criteria_from_values(classes: Union[None, str, Iterable] = None,
                                     z_min: Optional[float] = None, z_max: Optional[float] = None,
                                     intensity_min: Optional[float] = None, intensity_max: Optional[float] = None,
                                     return_number: Optional[int] = None,
                                     expression: str = "") -> PointCloudFilterCriteria:
    """Build point cloud criteria (ASPRS classes, Z / intensity ranges, return, expression).

    Raises:
        ValueError: When a bound is not a finite number.
    """
    for value, label in ((z_min, "z_min"), (z_max, "z_max"),
                         (intensity_min, "intensity_min"), (intensity_max, "intensity_max")):
        if value is not None:
            _finite(value, label)  # NaN would slip through the min <= max check
    ranges = []
    if z_min is not None or z_max is not None:
        ranges.append(AttributeRange("Z", z_min, z_max))
    if intensity_min is not None or intensity_max is not None:
        ranges.append(AttributeRange("Intensity", intensity_min, intensity_max))
    expression = (expression or "").strip()
    return PointCloudFilterCriteria(classification_codes=parse_class_codes(classes), ranges=tuple(ranges),
                                    return_number=int(return_number) if return_number else None,
                                    extra_clauses=(expression,) if expression else ())


@dataclass
class OperationReport:
    """Outcome of an operation on several layers.

    Attributes:
        done: Layers handled, as ``{layer_id: layer_name}`` in order.
        failed: ``{layer_name: message}`` for the layers that could not be handled.
        skipped: ``{layer_name: reason}`` for the layers left out on purpose
            (not filterable, not in the project, the source itself).
        error: Error that stopped the whole operation, empty otherwise.
        outputs: Files written, ``{layer_name: path}`` (exports); in a zip, the name of the file in it.
        details: Free information (timings, source geometry statistics).
        package: The one file holding an export: its zip, or else its single GeoPackage.
        tables: ``{layer_name: table}`` of the layers written into the single GeoPackage.
        styles: ``{layer_name: path}`` of the style files written beside the exported files.
    """

    done: Dict[str, str] = field(default_factory=dict)
    failed: Dict[str, str] = field(default_factory=dict)
    skipped: Dict[str, str] = field(default_factory=dict)
    error: str = ""
    outputs: Dict[str, str] = field(default_factory=dict)
    details: Dict = field(default_factory=dict)
    package: str = ""
    tables: Dict[str, str] = field(default_factory=dict)
    styles: Dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        """True when nothing stopped the operation and no layer failed."""
        return not self.error and not self.failed

    @property
    def done_ids(self) -> List[str]:
        return list(self.done)

    @property
    def done_names(self) -> List[str]:
        return list(self.done.values())

    def to_dict(self) -> Dict:
        """JSON-compatible view, layers by name (public API, REST); the keys of a package only when set."""
        data = {
            "ok": self.ok,
            "done": self.done_names,
            "failed": dict(self.failed),
            "skipped": dict(self.skipped),
            "error": self.error,
            "outputs": dict(self.outputs),
            "details": dict(self.details),
        }
        for key, value in (("package", self.package), ("tables", dict(self.tables)), ("styles", dict(self.styles))):
            if value:
                data[key] = value
        return data


_RASTER_KEYS = ("band", "mode", "minimum", "maximum", "classes", "expression", "derivative", "segments")
_POINT_CLOUD_KEYS = ("classes", "z_min", "z_max", "intensity_min", "intensity_max", "return_number", "expression")


def raster_selection_from_dict(data: Optional[Dict]) -> Optional[RasterSelection]:
    """:func:`raster_selection_from_values` from a JSON object; None when ``data`` is empty.

    Raises:
        ValueError: On unknown keys or an invalid selection.
    """
    if not data:
        return None
    if not isinstance(data, dict):
        raise ValueError(f"raster_selection must be an object, got {type(data).__name__}")
    unknown = sorted(set(data) - set(_RASTER_KEYS))
    if unknown:
        raise ValueError(f"unknown raster_selection keys: {', '.join(unknown)}")
    return raster_selection_from_values(**{key: value for key, value in data.items() if value is not None})


def point_cloud_criteria_from_dict(data: Union[None, str, Dict]) -> Optional[PointCloudFilterCriteria]:
    """:func:`point_cloud_criteria_from_values` from a JSON object or an expression string.

    Returns:
        None when ``data`` is empty.

    Raises:
        ValueError: On unknown keys or invalid values.
    """
    if not data:
        return None
    if isinstance(data, str):
        return point_cloud_criteria_from_values(expression=data)
    if not isinstance(data, dict):
        raise ValueError(f"point cloud criteria must be an object or an expression, got {type(data).__name__}")
    unknown = sorted(set(data) - set(_POINT_CLOUD_KEYS))
    if unknown:
        raise ValueError(f"unknown point cloud criteria keys: {', '.join(unknown)}")
    criteria = point_cloud_criteria_from_values(**{key: value for key, value in data.items() if value is not None})
    return None if criteria.is_empty else criteria
