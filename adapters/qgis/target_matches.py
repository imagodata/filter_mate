# -*- coding: utf-8 -*-
"""The features of other layers that a choice of features designates, before anything is filtered: how many, and which.

Read in a worker from snapshots of the layers, with the rules of the engines that filter (adapters/backends): the features
chosen are united, then the union gets the buffer; BBOX alone compares the box of each of them; a centroid is a point on
the surface; a buffer around features in degrees or in feet is drawn in the UTM zone of their layer
(core/geometry/crs_utils.metric_crs_for). The numbers are those of the
features that have the relation: what Filter leaves, but for « Add » and « Exclude », which add them to the filter
already set or take them away from it. What the engines could read in another way, and what is too long to read, has no
number: none is better than a wrong one.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Sequence, Set, Tuple

MOST_CHOSEN = 2000  # features chosen
MOST_READ = 60000  # features of one target read around the choice
MOST_SECONDS = 6.0  # for all the targets

REPLACE, REFINE, ADD, EXCLUDE = WAYS = "replace", "refine", "add", "exclude"


@dataclass(frozen=True)
class Relation:
    predicates: Tuple[str, ...]  # labels of filtermate_core.domain.filter_options
    distance: float = 0.0
    ends: int = 0  # 0 round, 1 flat, 2 square
    segments: int = 8
    centroid: bool = False  # of the features chosen
    way: str = REPLACE  # what becomes of the filter the targets have


@dataclass
class Target:
    layer_id: str
    shown: Any  # QgsVectorLayerFeatureSource of the layer as it is filtered now
    whole: Any  # the same without its filter; None: ``shown`` is all there is to read
    to_target: Any  # QgsCoordinateTransform from the source geometry to the layer, None when they share their CRS
    centroid: bool = False
    by_box: bool = True  # its provider answers a rectangle with the features whose box meets it, not their shape
    in_database: bool = False  # PostGIS draws the buffer: round it is a circle, and in the units of the target


@dataclass
class Match:
    count: Optional[int] = None  # those that have the relation; None: not counted
    ids: Optional[Set[int]] = field(default=None)  # those among the features shown now
    everywhere: Optional[int] = None  # those that have it without the filter of the layer too


def left(way: str, shown: Optional[int], kept: Optional[int], everywhere: Optional[int],
         filtered: bool, rest: Optional[int] = None) -> Optional[int]:
    """How many features a layer shows once a choice is combined with its filter by the word ``way``.

    Args:
        shown: The features it shows now.
        kept: Those among them the choice keeps.
        everywhere: Those the choice keeps in the layer without its filter.
        filtered: It has a filter. Without one, the first is set as it is; « Exclude » takes the choice away.
        rest: Those among the features shown that an expression taken away leaves, when they were counted: not
            ``shown - kept``, the features it says nothing of (NULL) go with those it keeps.

    Returns:
        None when a number this word needs is not known, or when the number found contradicts the word (« Add » that
        would hide features, « Refine » that would show more): something was not read as the engines read it. When
        ``shown`` is what PostgreSQL estimates (``feature_count.Estimate``), nothing is compared with it, and what is
        found from it is an estimate too. The count of a result that is not exactly what was asked is compared
        (``feature_count.Approximate``).
    """
    if way == EXCLUDE:
        found = rest if rest is not None else None if shown is None or kept is None else shown - kept
        derived = rest is None
    elif way == REFINE or not filtered:
        found, derived = kept, False
    elif way == REPLACE:
        return everywhere
    else:
        found = None if shown is None or kept is None or everywhere is None else shown + everywhere - kept
        derived = True
    if found is None or shown is None:
        return found
    if found < 0:
        return None
    about = getattr(shown, "estimated", False)
    if not about or getattr(shown, "counted", False):
        if found < shown if way == ADD and filtered else found > shown:
            return None
    return type(shown)(found) if about and derived else found


class _NotSure(Exception):
    """Too long to read, or read otherwise by one engine or the other."""


_NOT_READ = (_NotSure, TimeoutError)


class Source:
    """What the targets are compared with."""

    def __init__(self, geometries: Sequence[Any], relation: Relation, to_metric: Any = None) -> None:
        from qgis.core import QgsGeometry, QgsWkbTypes
        shapes = []
        for geometry in geometries:
            shape = QgsGeometry(geometry)
            if shape.isNull() or shape.isEmpty():
                continue
            if relation.centroid:
                shape = shape.pointOnSurface()
            if to_metric is not None:
                shape.transform(to_metric)
            shapes.append(shape)
        if not shapes:
            raise _NotSure()
        self.relation = relation
        self.boxes = [_buffer(shape, relation).boundingBox() for shape in shapes] \
            if "BBOX" in relation.predicates else []
        self.bare = shapes[0] if len(shapes) == 1 else QgsGeometry.unaryUnion(shapes)
        if self.bare.isNull() or self.bare.isEmpty() \
                or "GeometryCollection" in QgsWkbTypes.displayString(self.bare.wkbType()):
            raise _NotSure()
        self.shape = _buffer(self.bare, relation)
        if self.shape.isNull() or self.shape.isEmpty():  # eaten by a negative distance
            raise _NotSure()


def _buffer(shape: Any, relation: Relation) -> Any:
    from qgis.core import Qgis, QgsGeometry
    if not relation.distance:
        return shape
    ends = getattr(Qgis, "EndCapStyle", None)
    joins = getattr(Qgis, "JoinStyle", None)
    names = ("Round", "Flat", "Square")
    if ends is not None and joins is not None:
        made = shape.buffer(relation.distance, relation.segments, getattr(ends, names[relation.ends]), joins.Round, 2.0)
    else:
        caps = (QgsGeometry.CapRound, QgsGeometry.CapFlat, QgsGeometry.CapSquare)
        made = shape.buffer(relation.distance, relation.segments, caps[relation.ends], QgsGeometry.JoinStyleRound, 2.0)
    return made.makeValid() if relation.distance < 0 and not made.isEmpty() else made


class _Matcher:
    """``target <predicate> source``, for at least one of the predicates."""

    def __init__(self, source: Source, target: Target) -> None:
        from qgis.core import QgsGeometry, QgsRectangle
        relation = source.relation
        self._predicates = tuple(relation.predicates)
        shape, bare = QgsGeometry(source.shape), QgsGeometry(source.bare)
        if target.to_target is not None:
            if source.boxes:  # the box of a shape in another CRS is not the one the engines compare
                raise _NotSure()
            shape.transform(target.to_target)
        self._shape = shape  # the engine reads its memory
        self._engine = QgsGeometry.createGeometryEngine(shape.constGet())
        self._engine.prepareGeometry()
        self._boxes = source.boxes
        self._box = QgsRectangle(shape.boundingBox())
        for box in source.boxes:
            self._box.combineExtentWith(box)
        self._bare, self._reach = bare, None
        if target.in_database and relation.distance:
            if target.to_target is not None:
                raise _NotSure()
            if relation.distance > 0 and not relation.ends:
                self._reach = relation.distance

    def box(self) -> Any:
        return self._box

    def _apart(self, geometry: Any) -> None:
        """Out of the buffer as it is drawn, and in the circle the database measures."""
        if self._reach is not None and geometry.boundingBox().intersects(self._box) \
                and self._bare.distance(geometry) <= self._reach:
            raise _NotSure()

    def keeps(self, geometry: Any) -> bool:
        if self._boxes:
            own = geometry.boundingBox()
            if any(box.intersects(own) for box in self._boxes):
                return True
        shape = geometry.constGet()
        if not self._engine.intersects(shape):
            self._apart(geometry)
            return False
        engine = self._engine
        return any(predicate == "Intersect"
                   or (predicate == "Contain" and engine.within(shape))  # the target contains the source
                   or (predicate == "Are within" and engine.contains(shape))
                   or (predicate == "Equal" and engine.isEqual(shape))
                   or (predicate == "Touch" and engine.touches(shape))
                   or (predicate == "Overlap" and engine.overlaps(shape))
                   or (predicate == "Cross" and engine.crosses(shape)) for predicate in self._predicates)

    def misses(self, geometry: Any) -> bool:
        if self._engine.intersects(geometry.constGet()):
            return False
        self._apart(geometry)
        return True


def _read(task: Any, source: Any, matcher: _Matcher, target: Target, until: float) -> Set[int]:
    from qgis.core import QgsFeatureRequest
    relation = matcher._predicates
    request = QgsFeatureRequest().setNoAttributes()
    disjoint = "Disjoint" in relation
    if not disjoint and (target.by_box or "BBOX" not in relation):
        request.setFilterRect(matcher.box())
    test = matcher.misses if disjoint else matcher.keeps
    found, read = set(), 0
    for feature in task.features(request, source):
        read += 1
        if read > MOST_READ or time.monotonic() > until:
            raise _NotSure()
        if not feature.hasGeometry():
            if disjoint:  # apart from everything, or from nothing: the engines differ
                raise _NotSure()
            continue
        geometry = feature.geometry()
        if target.centroid:
            geometry = geometry.pointOnSurface()
            if geometry.isNull():
                continue
        if test(geometry):
            found.add(feature.id())
    return found


def match(task: Any, target: Target, source: Source, until: float) -> Match:
    predicates = source.relation.predicates
    if not predicates or ("Disjoint" in predicates and len(predicates) > 1):
        return Match()
    matcher = _Matcher(source, target)
    shown = _read(task, target.shown, matcher, target, until)
    if target.whole is None:
        return Match(len(shown), shown, len(shown))
    if source.relation.way in (REPLACE, ADD):  # Filter looks in what the filter of the target hides too
        everywhere = len(_read(task, target.whole, matcher, target, until))
        return Match(everywhere, shown, everywhere)
    try:
        everywhere = len(_read(task, target.whole, matcher, target, until))
    except _NOT_READ:  # what another word would give
        everywhere = None
    return Match(len(shown), shown, everywhere)


def match_all(task: Any, geometries: Sequence[Any], targets: Sequence[Target], relation: Relation,
              to_metric: Any = None) -> Dict[str, Match]:
    """``{layer id: Match}``, each target read on its own: one too long leaves the others their numbers."""
    from qgis.core import QgsCsException
    until = time.monotonic() + MOST_SECONDS
    found: Dict[str, Match] = {target.layer_id: Match() for target in targets}
    try:
        source = Source(geometries, relation, to_metric)
    except (_NotSure, QgsCsException):
        return found
    for target in targets:
        if task.isCanceled():
            return {}
        try:
            found[target.layer_id] = match(task, target, source, until)
        except (_NotSure, QgsCsException, TimeoutError):
            pass
    return found


def read_request(layer: Any, text: str) -> Any:
    """The features ``text`` keeps, read in a worker as the thread of the interface reads them: the variables it
    names, the measures of the project. None when a worker cannot (it reads the layer or the project itself)."""
    from qgis.core import QgsExpression, QgsFeatureRequest

    from .async_query import request_reads_fields, unsafe_virtual_fields, worker_expression_context
    expression, fields = QgsExpression(text), layer.fields()
    columns = expression.referencedColumns()
    every = QgsFeatureRequest.ALL_ATTRIBUTES in columns
    if expression.hasParserError() or (not every and any(fields.lookupField(name) < 0 for name in columns)):
        return None
    context = worker_expression_context(layer, text)
    if context is None:
        return None
    request = QgsFeatureRequest().setFilterExpression(text).setExpressionContext(context)
    if not every:
        request.setSubsetOfAttributes(sorted({fields.lookupField(name) for name in columns}))
    return None if request_reads_fields(request, unsafe_virtual_fields(layer), fields) else request
