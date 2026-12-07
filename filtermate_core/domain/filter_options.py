# -*- coding: utf-8 -*-
"""The one catalog of the filter options: predicates, combine operators, buffer types.

Every list of the plugin reads it: the FILTERING tab, the custom panels, the public API, REST, MCP, the agent and
both engines (native SQL and cross). A predicate is known by its label (the key of the API and of saved
favorites), by a lower-case alias, by its SQL name or by its index among the listed labels; the indexes 0 to 7
are those of the Processing enum and never move, BBOX comes after them.

BBOX keeps a target whose bounding box meets the bounding box of at least one source element (after its
buffer), never the box of their union.
"""
import math
from dataclasses import dataclass
from typing import Dict, Optional, Tuple, Union

BBOX = "BBOX"


@dataclass(frozen=True)
class Predicate:
    """A spatial predicate and its spelling in each engine.

    Attributes:
        label: Key of the API, of favorites and of the FILTERING combo.
        aliases: Other accepted spellings (lower-case names of the vector engine).
        sql: Name in the native engine (a SQL function, or ``BBOX`` written by :func:`sql_predicate_call`).
        qgis_code: Code of ``native:selectbylocation``; None when that algorithm has no such predicate.
        expression: Function of the QGIS expression engine.
        geometry_method: ``QgsGeometry`` method testing ``target.<method>(source)``.
        listed: Offered to the user (covers and coveredby are known to the native engine only).
    """

    label: str
    aliases: Tuple[str, ...]
    sql: str
    qgis_code: Optional[int]
    expression: str
    geometry_method: str
    listed: bool = True


PREDICATES: Tuple[Predicate, ...] = (
    Predicate("Intersect", ("intersects",), "ST_Intersects", 0, "intersects", "intersects"),
    Predicate("Contain", ("contains",), "ST_Contains", 1, "contains", "contains"),
    Predicate("Disjoint", ("disjoint",), "ST_Disjoint", 2, "disjoint", "disjoint"),
    Predicate("Equal", ("equals",), "ST_Equals", 3, "equals", "equals"),
    Predicate("Touch", ("touches",), "ST_Touches", 4, "touches", "touches"),
    Predicate("Overlap", ("overlaps",), "ST_Overlaps", 5, "overlaps", "overlaps"),
    Predicate("Are within", ("within",), "ST_Within", 6, "within", "within"),
    Predicate("Cross", ("crosses",), "ST_Crosses", 7, "crosses", "crosses"),
    Predicate(BBOX, ("bbox",), BBOX, None, "bbox", "boundingBoxIntersects"),
    Predicate("covers", (), "ST_Covers", 1, "contains", "contains", listed=False),
    Predicate("coveredby", (), "ST_CoveredBy", 6, "within", "within", listed=False),
)

PREDICATE_LABELS: Tuple[str, ...] = tuple(item.label for item in PREDICATES if item.listed)

COMBINE_OPERATORS: Tuple[str, ...] = ("AND", "AND NOT", "OR")

# End cap styles of the buffer, in the order of their integer in the native engine (0, 1, 2).
BUFFER_TYPES: Tuple[str, ...] = ("Round", "Flat", "Square")

_BY_NAME = {}
for _item in PREDICATES:
    for _name in (_item.label, *_item.aliases, _item.sql):
        _BY_NAME.setdefault(_name, _item)
        _BY_NAME.setdefault(_name.lower(), _item)
del _item, _name


def predicate(value: Union[str, int]) -> Predicate:
    """The predicate named by a label, an alias, a SQL name or an index of :data:`PREDICATE_LABELS`.

    Raises:
        ValueError: On an unknown predicate or an index out of range.
    """
    if isinstance(value, int) and not isinstance(value, bool):
        if not 0 <= value < len(PREDICATE_LABELS):
            raise ValueError(f"predicate index out of range: {value}")
        return _BY_NAME[PREDICATE_LABELS[value]]
    name = str(value).strip()
    found = _BY_NAME.get(name) or _BY_NAME.get(name.lower())
    if found is None:
        raise ValueError(f"unknown predicate {value!r}, expected one of {', '.join(PREDICATE_LABELS)}")
    return found


def native_predicate_names() -> Dict[str, str]:
    """Every accepted spelling of a predicate (label, alias) and its name in the native engine."""
    return {name: item.sql for item in PREDICATES for name in (item.label, *item.aliases)}


def native_processing_codes() -> Dict[str, int]:
    """The ``native:selectbylocation`` code of each native name that has one (BBOX has none)."""
    return {item.sql: item.qgis_code for item in PREDICATES if item.qgis_code is not None}


def sql_predicate_call(sql_name: str, target: str, source: str, dialect: str) -> str:
    """The SQL testing ``target <predicate> source`` in ``dialect`` (``postgresql`` or ``spatialite``).

    BBOX is the index operator ``&&`` in PostGIS and ``MbrIntersects`` in Spatialite; every other predicate is
    its SQL function.

    Raises:
        ValueError: On an unknown dialect.
    """
    if dialect not in ("postgresql", "spatialite"):
        raise ValueError(f"unknown SQL dialect {dialect!r}")
    if sql_name == BBOX:
        return f"({target} && {source})" if dialect == "postgresql" else f"MbrIntersects({target}, {source})"
    return f"{sql_name}({target}, {source})"


# Providers of QGIS whose rectangle filter compares the bounding box of a feature (seen in QGIS 3.44 and 4.3).
# OGR (GeoPackage, Shapefile, GeoJSON, FlatGeobuf, SQLite) gives a rectangle the features whose SHAPE meets it:
# GDAL tests the geometry itself. A provider not named here is not trusted to compare boxes.
BOX_READING_PROVIDERS = frozenset(("memory", "postgres", "spatialite"))


def reads_rectangles_by_box(provider_key: Optional[str]) -> bool:
    """True when a rectangle filter of this provider keeps every feature whose bounding box meets it.

    BBOX needs them all; elsewhere the features are read with :func:`box_expression`.
    """
    return str(provider_key or "").lower() in BOX_READING_PROVIDERS


def box_expression(xmin: float, ymin: float, xmax: float, ymax: float) -> Optional[str]:
    """The QGIS expression keeping the features whose bounding box meets a rectangle, in the CRS of their layer.

    The bounds are compared: ``intersects_bbox(a, b)`` tests the shape of ``a`` against the box of ``b``, and no
    function of the expression engine tests two boxes. None for a rectangle without finite bounds.
    """
    bounds = [float(value) for value in (xmin, ymin, xmax, ymax)]
    if not all(math.isfinite(value) for value in bounds):
        return None
    xmin, ymin, xmax, ymax = (repr(value) for value in bounds)
    return (f"x_min($geometry) <= {xmax} AND x_max($geometry) >= {xmin} "
            f"AND y_min($geometry) <= {ymax} AND y_max($geometry) >= {ymin}")


def buffer_type_index(label: str) -> int:
    """The integer of a buffer end cap style (Round 0, Flat 1, Square 2).

    Raises:
        ValueError: On an unknown style.
    """
    try:
        return BUFFER_TYPES.index(str(label).strip().capitalize())
    except ValueError:
        raise ValueError(f"unknown buffer type {label!r}, expected one of {', '.join(BUFFER_TYPES)}") from None
