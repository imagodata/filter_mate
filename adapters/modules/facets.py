# -*- coding: utf-8 -*-
"""The layers two panels read together, each read once, without the filter these panels wrote on them.

Their widgets then count what every choice but their own leaves (``core/modules/facets.py``) without asking the
database at each click, and show the same numbers before Filter and after it: what it wrote is told apart from the
filter each layer had, and the features it hides are still read here, on a copy of the layer.
"""
from __future__ import annotations

import logging
from collections import OrderedDict
from functools import lru_cache
from types import MappingProxyType
from typing import Any, Callable, Collection, Dict, FrozenSet, Hashable, Iterable, List, Mapping, NamedTuple, Optional, \
    Sequence, Set, Tuple

from qgis.core import (
    QgsExpression, QgsExpressionContext, QgsExpressionContextUtils, QgsFeatureRequest, QgsVectorLayer,
    QgsVectorLayerFeatureSource,
)

from ...core.agent.widgets import conjuncts, recomposed
from ...core.modules import facet_rows, kinds, periods
from ...core.modules.choosers import CARDS, PICK, RECORD, RELATED, RESULTS, TITLE, same_choice, under
from ...core.modules.facet_rows import Column
from ...core.modules.facets import Criterion, Facets, Follow, Link, ancestors, crossed, grouped, in_order, \
    linked, subject_of
from ...core.modules.selection_summary import selected_counts
from ...core.agent.widgets import category_bars, histogram_bars, label_bars, read_range
from ..agent import agent_widgets
from ..qgis.main_thread_reads import worker_source
from ..qgis.whole_layer import keeps_ids
from .long_reads import LongReads, Unread, Waits, apart, geopackage, is_long, long_file, read_in, to_read

logger = logging.getLogger("FilterMate.Modules")

Key = Tuple[str, str]  # (panel, widget)
MOST_TABLES = 12
MOST_TOGETHER = 300_000  # features of the layers crossed at each click: the next layers count by themselves
MOST_LINKED = 3  # the features linked to the one a card shows, told one by one


class Table:
    """The values of a layer, by feature: those of the filter ``base``, the features the panels filtered out too."""

    __slots__ = ("base", "stamp", "ids", "columns", "notes", "late")

    def __init__(self, base: str, stamp: Hashable) -> None:
        self.base, self.stamp = base, stamp
        self.ids: Optional[FrozenSet[int]] = None
        self.columns: Dict[Column, Dict[int, Any]] = {}
        self.notes: Dict[Hashable, Any] = {}  # what was worked out on the whole table: the bars of a chart
        self.late = False  # whether a task read it


@lru_cache(maxsize=128)
def cut(text: str) -> Tuple[str, ...]:
    """``conjuncts``: a filter on the keys of a linked layer is long, and read at each click."""
    return tuple(conjuncts(text))


@lru_cache(maxsize=64)
def _without(text: str, parts: Tuple[str, ...]) -> str:
    """The filter ``text`` without the conditions ``parts`` of the panels, wherever they still stand."""
    return recomposed(text, parts, ())


# Their result only depends on their arguments
_STEADY_FUNCTIONS = frozenset("""
    abs area asin atan atan2 acos bounds_height bounds_width ceil centroid char coalesce concat cos day day_of_week degrees
    exp floor format format_date format_number geom_to_wkt hour if left length ln log log10 lower lpad make_date
    max min minute month num_geometries num_points nullif perimeter radians regexp_match regexp_replace regexp_substr
    replace right round rpad second sin sqrt strpos substr tan title to_bool to_date to_datetime to_int to_real to_string
    to_time trim try upper week x x_max x_min y y_max y_min year $geometry $id $x $y""".split())


def _stored(layer, column: Column) -> bool:
    """Whether the values of ``column`` only change with the layer: a field of its own, or an expression that reads
    nothing else (no join, no virtual field, no variable, no aggregate, no date of the day)."""
    is_expression, text = column
    fields = layer.fields()

    def own(name: str) -> bool:
        index = fields.lookupField(name)
        origin = fields.fieldOrigin(index) if index >= 0 else None
        return origin is not None and int(getattr(origin, "value", origin)) in (1, 3)
    if not is_expression:
        return own(text)
    expression = QgsExpression(text)
    names = expression.referencedColumns()
    return (not expression.hasParserError() and not expression.referencedVariables()
            and expression.referencedFunctions() <= _STEADY_FUNCTIONS
            and not (layer.isEditable() and expression.needsGeometry())  # a vertex moved says nothing of it
            and QgsFeatureRequest.ALL_ATTRIBUTES not in names and all(own(name) for name in names))


def _context(layer, fields) -> QgsExpressionContext:
    """With the project and ``layer`` in its scopes; None for ``layer``: the values of its fields alone, in a task."""
    context = QgsExpressionContext([] if layer is None else QgsExpressionContextUtils.globalProjectLayerScopes(layer))
    context.setFields(fields)
    return context


def _readable(layer, column: Column) -> bool:
    """Whether ``layer`` still has what ``column`` reads."""
    is_expression, text = column
    if not is_expression:
        return layer.fields().lookupField(text) >= 0
    return QgsExpression(text).prepare(_context(layer, layer.fields()))


Values = Dict[Column, Dict[int, Any]]


def _read(layer, columns: Sequence[Column], most: int, asked=None) -> Optional[Values]:
    """The values of ``columns`` in one pass over ``layer``; without a column, its features alone (under None).
    ``asked``: the layer of the project ``layer`` is a copy of: expressions are about that one (@layer, aggregates)."""
    planned = _planned(layer, columns, most, layer if asked is None else asked)
    if planned is None:
        return None
    request, gather = planned
    return gather(layer.getFeatures(request))


def _planned(layer, columns: Sequence[Column], most: int, asked
             ) -> Optional[Tuple[QgsFeatureRequest, Callable[[Iterable[Any]], Optional[Values]]]]:
    """What ``_read`` asks of ``layer``, and what makes the values of the features it gives; None when it has not what
    ``columns`` read. ``asked``: as for ``_context``."""
    fields = layer.fields()
    request = QgsFeatureRequest().setLimit(most + 1)
    readers: List[Tuple[Optional[Column], Callable]] = []
    attributes, every, context, geometry = set(), False, None, False
    for column in columns:
        is_expression, text = column
        if not is_expression:
            index = fields.lookupField(text)
            if index < 0:
                return None
            attributes.add(index)
            readers.append((column, lambda feature, index=index: feature.attribute(index)))
            continue
        if context is None:
            context = _context(asked, fields)
        expression = QgsExpression(text)
        if not expression.prepare(context):
            return None
        names = expression.referencedColumns()
        every = every or QgsFeatureRequest.ALL_ATTRIBUTES in names
        attributes.update(index for index in map(fields.lookupField, names) if index >= 0)
        geometry = geometry or expression.needsGeometry()
        readers.append((column, lambda _feature, expression=expression: expression.evaluate(context)))
    if not geometry:
        request.setFlags(QgsFeatureRequest.Flag.NoGeometry)
    if not every:
        request.setSubsetOfAttributes(sorted(attributes))

    def gather(features: Iterable[Any]) -> Optional[Values]:
        found: Dict[Any, Dict[int, Any]] = {column: {} for column, _read_one in readers} or {None: {}}
        count = 0
        for feature in features:
            count += 1
            if count > most:
                return None
            key = feature.id()
            if context is not None:
                context.setFeature(feature)
            if not readers:
                found[None][key] = None
            for column, read_one in readers:
                found[column][key] = agent_widgets._plain(read_one(feature))
        return found
    return request, gather


class Tables:
    """The layers read, kept from one click to the next while their data, and what filters them besides the panels
    that read them, stay.

    Args:
        reads: What reads the long ones in a task, while ``in_tasks`` is set (``PanelFacets.in_tasks``); else all of
            them are read at once.
    """

    def __init__(self, reads: Optional[LongReads] = None) -> None:
        self.reads, self.in_tasks = reads, False
        self._kept: "OrderedDict[Tuple[str, Tuple[str, ...]], Table]" = OrderedDict()
        self._turn: set = set()  # those a task read, asked for since ``turn``: never let go for another one
        self._shown: Dict[str, Tuple[Hashable, FrozenSet[int]]] = {}
        self._fresh: set = set()  # the (table, column) that change without a word, read since ``turn``
        self._refused: Dict[Hashable, Hashable] = {}  # {what was not read: the state it was in}
        self._late: Dict[Hashable, bool] = {}  # what is long and waits for its turn: neither copied nor counted meanwhile

    def turn(self) -> None:
        """Another refresh: the values of an expression or of a join are read again."""
        self._fresh.clear()
        self._turn.clear()

    def forget(self) -> None:
        self._kept.clear()
        self._shown.clear()
        self._fresh.clear()
        self._refused.clear()
        self._late.clear()

    def table(self, layer, parts: Tuple[str, ...], columns: Iterable[Column], stamp: Hashable,
              most: Optional[int] = None) -> Optional[Table]:
        """``layer`` without the conditions ``parts``, with the values of ``columns``; None when it is not read: a web
        service, more than ``most`` features, or features hidden by the panels that cannot be read under the ids the
        layer gives them. ``Waits`` while a task reads it. ``columns``: those it has (``_readable``)."""
        from ..public_api.introspection import MAX_STAT_FEATURES, _refuse_web_service
        text = agent_widgets.filter_of(layer)
        base = _without(text, parts) if parts else text
        key = (layer.id(), cut(base))
        most = MAX_STAT_FEATURES if most is None else min(most, MAX_STAT_FEATURES)
        state = (stamp, text, layer.isEditable(), most)
        if self._refused.get(key) == state:
            return None
        table = self._kept.get(key)
        if table is not None and table.stamp != stamp:
            del self._kept[key]  # its data changed
            table = None
        columns = list(dict.fromkeys(columns))
        missing = [column for column in columns if table is None or column not in table.columns
                   or (key, column) not in self._fresh and not _stored(layer, column)]
        if table is None or missing:
            try:
                _refuse_web_service(layer)
            except ValueError:
                return None
            try:
                found = self._values(layer, base, text, missing, stamp, most)
            except Unread:  # ``reads`` says when it is tried again; Filter reads it all the same
                return None
            if found is None:
                self._noted(self._refused, key, state)
                return None
            read, ids, late = found
            if table is not None and table.ids != ids:
                # Its features changed without a signal: what was read before is not theirs
                del self._kept[key]
                table = None
                if any(column not in read for column in columns):
                    return self.table(layer, parts, columns, stamp, most)
            if table is None:
                table = Table(base, stamp)
                table.ids = ids
            table.late |= late
            table.columns.update((column, values) for column, values in read.items() if column is not None)
            if any(column is not None for column in read):
                table.notes.clear()
            self._kept[key] = table
            self._fresh.update((key, column) for column in missing)
            for old in [old for old in self._kept if old != key and old not in self._turn]:
                if len(self._kept) <= MOST_TABLES:
                    break
                del self._kept[old]
        if table.late:
            self._turn.add(key)
        self._kept.move_to_end(key)
        return table

    @staticmethod
    def _noted(notes: Dict[Hashable, Any], key: Hashable, value: Any) -> None:
        """``value`` for ``key``, the last of the ``MOST_TABLES`` that ``notes`` holds."""
        notes.pop(key, None)
        while len(notes) >= MOST_TABLES:
            notes.pop(next(iter(notes)))
        notes[key] = value

    def _values(self, layer, base, text, missing, stamp, most) -> Optional[Tuple[Values, FrozenSet[int], bool]]:
        """The values of the columns ``missing`` of ``layer`` filtered by ``base``, its features, and whether a task read
        them: when it is long (``Waits``, ``in_tasks``) and they only change with it. Else they are read now."""
        from ..qgis.feature_count import features_to_read
        reads = self.reads if self.in_tasks else None
        asked = (layer.id(), base, text, stamp, tuple(missing), most)
        given = reads.taken(asked) if reads is not None else None
        if given is not None:
            found = given[0]
        else:
            copied = base != text
            if copied and (layer.isEditable() or not keeps_ids(layer)):
                return None
            in_task = reads is not None and all(_stored(layer, column) for column in missing)
            if in_task and copied and long_file(layer) is not None:  # QGIS reads it whole to open it: the task does
                planned = _planned(layer, missing, most, None)
                return None if planned is None else reads.read(asked, layer, _in_task(planned, layer, base=base))
            if in_task and reads.busy and asked in self._late:
                raise Waits
            source = _copy_of(layer, base) if copied else layer
            if source is None:
                return None
            count = to_read(source) if in_task else features_to_read(source)
            if isinstance(count, int) and count > most:
                return None
            if is_long(count):
                if in_task:
                    self._noted(self._late, asked, True)
                    planned = _planned(source, missing, most, None)
                    return None if planned is None else reads.read(
                        asked, layer, _in_task(planned, layer, source if copied else None), source)
                if self.reads is not None and reads is None:
                    self.reads.forget()  # wanted now: a task would read it a second time, and slow this one down
            read = _read(source, missing, most, layer)
            found = None if read is None else (read, frozenset(next(iter(read.values()))), None)
        if found is None:
            return None
        read, ids, shown = found
        if base == text or shown is not None:
            self._shows(layer, stamp, ids if base == text else shown)
        if base != text and not self.shown(layer, stamp) <= ids:
            logger.debug("The copy of %s does not name its features as it does", layer.name())
            return None
        return read, ids, given is not None

    def _shows(self, layer, stamp: Hashable, ids: FrozenSet[int]) -> None:
        self._shown.pop(layer.id(), None)
        while len(self._shown) >= MOST_TABLES:
            self._shown.pop(next(iter(self._shown)))
        self._shown[layer.id()] = ((layer.subsetString() or "", stamp), ids)

    def shown(self, layer, stamp: Hashable) -> FrozenSet[int]:
        """The features ``layer`` shows now, with its filter."""
        held = self._shown.get(layer.id())
        if held is None or held[0] != (layer.subsetString() or "", stamp):
            self._shows(layer, stamp, frozenset(layer.allFeatureIds()))
        return self._shown[layer.id()][1]


def _in_task(planned, layer, copy=None, base: Optional[str] = None
             ) -> Callable[[Any], Optional[Tuple[Values, FrozenSet[int], Optional[FrozenSet[int]]]]]:
    """What a task runs to read ``layer`` as it was ``planned`` (``LongReads``): the values, the features they are of, and
    those it shows when they are read elsewhere: on a ``copy`` of it, or on one the task opens, filtered by ``base``."""
    request, gather = planned
    source = None if copy is None else worker_source(QgsVectorLayerFeatureSource(copy), copy)
    shown_in, file = geopackage(layer), None if base is None else apart(layer)
    read_from = shown_in if copy is None else geopackage(copy)

    def compute(task):
        opened, there = None, source
        try:
            if file is not None:
                from ..backends.source_refusal import unfiltered_copy
                opened = unfiltered_copy(file)
                if opened is None or base and not opened.setSubsetString(base):
                    raise Unread
                there = QgsVectorLayerFeatureSource(opened)
            read = read_in(task, request, gather, read_from, there)
            if read is None:
                return None
            ids = frozenset(next(iter(read.values())))
            if there is None:
                return read, ids, None
        finally:
            opened = there = None  # let go in the thread that opened it, whatever an error keeps of this call
        bare = QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry).setNoAttributes()
        return read, ids, read_in(task, bare, lambda features: frozenset(feature.id() for feature in features), shown_in)
    return compute


def _copy_of(layer, base: str) -> Optional[QgsVectorLayer]:
    """``layer`` filtered by ``base`` only, without touching it; None when it cannot be."""
    try:
        copy = layer.clone()
        if copy is None or not copy.isValid():
            return None
        return copy if (copy.subsetString() or "") == base or copy.setSubsetString(base) else None
    except (AttributeError, RuntimeError, TypeError):
        logger.debug("A layer was not copied to be read", exc_info=True)
        return None


class Dates(NamedTuple):
    """The bars of a period, what is left in each, and how many are older than the first one."""

    spans: periods.Spans
    counts: List[int]
    older: int


class Record(NamedTuple):
    """The feature a card shows.

    Attributes:
        values: ``[(field, value)]``.
        place, count: Where it is among the features left (None: not among them), and how many they are.
        before, after: ``(key, name)`` of the ones beside it; None at an end.
        linked: What is told of the features linked to it, the last ones first.
        linked_count, among: How many of them there are, how many have one of the values asked for; None: not told.
    """

    key: Any
    title: Any
    subtitle: Any
    values: List[Tuple[str, Any]]
    place: Optional[int]
    count: int
    before: Optional[Tuple[Any, Any]]
    after: Optional[Tuple[Any, Any]]
    linked: List[List[Any]]
    linked_count: Optional[int]
    among: Optional[int]


class Results(NamedTuple):
    """``[(key, [the name, its fields, how many are linked to it])]`` of the first features left, and how many are."""

    lines: List[Tuple[Any, List[Any]]]
    count: int


class Panel(NamedTuple):
    """A panel as it is read: its widgets found in their layers, the choices its charts show, the conditions it has
    on each layer; ``auto``: it filters by itself, its choices never wait for Filter; ``duo``: the panels it works
    with, itself among them, () for itself alone."""

    name: str
    rows: Sequence[Dict[str, Any]]
    picks: Mapping[str, dict]
    applied: Mapping[str, Mapping[str, Any]]
    auto: bool = False
    duo: Tuple[str, ...] = ()


class Reading:
    """What the choices of the panels read together leave now.

    Args:
        facets: ``{panel: its choices on the layers they all read}``.
        tables: The layers read.
        shown: The features a layer shows now, with its filter.
        waiting: The choices no filter holds yet.
        unwritten: Those Filter leaves out.
        names: How ``facets`` names each widget.
        rows: The widgets of the panels.
        links: The links between the layers read.
        own: The panels read, when ``rows`` holds those of other panels too.
        apart: The layers where a panel that is not counted here waits for its Filter: what is selected there is
            its own, and is neither taken back nor replaced from this reading.
    """

    def __init__(self, facets: Mapping[str, Facets], tables: Mapping[str, Table],
                 shown: Callable[[str], FrozenSet[int]], waiting: FrozenSet[str], unwritten: FrozenSet[str],
                 names: Mapping[Key, str], rows: Mapping[Key, dict] = MappingProxyType({}),
                 links: Sequence[Link] = (), own: Iterable[str] = (), apart: Iterable[str] = ()) -> None:
        self._facets, self._tables, self._shown = dict(facets), dict(tables), shown
        self.apart = frozenset(apart)
        self._waiting, self._unwritten, self._names = waiting, unwritten, dict(names)
        self._rows, self._links = dict(rows), tuple(links)
        own = frozenset(own)
        # The widgets of the panels read, without those of the panels beside them: a card and the results that show
        # one choice are of one duo
        self._mine = {key: row for key, row in self._rows.items() if not own or key[0] in own}

    @property
    def layers(self) -> Tuple[str, ...]:
        return tuple(self._tables)

    @property
    def told(self) -> Tuple[str, ...]:
        """The layers the choices are about, the subject of the duo first, then what is linked under it: not the
        districts above, which only lead to the places."""
        facets = next(iter(self._facets.values()))
        above = ancestors(facets.links, facets.subject)
        return tuple(dict.fromkeys(layer for layer in (facets.subject, *self._tables) if layer not in above))

    def kept(self, layer_id: str, without: Iterable[str] = ()) -> Optional[FrozenSet[int]]:
        """The features of a layer every choice leaves, but those of the widgets ``without``; None: all of them."""
        return crossed(tuple(self._facets.values()), layer_id, without)

    def covers(self, layer_id: str) -> bool:
        return layer_id in self._tables

    def joined(self, layer_id: str, other: str) -> bool:
        """Whether a choice made on ``layer_id`` changes what is kept of ``other``: the two layers are read here,
        and links lead from one to the other."""
        return self.covers(layer_id) and self.covers(other) and linked(self._links, layer_id, other)

    def counts(self, row: Mapping[str, Any]) -> bool:
        """Whether the figures of ``row`` are counted here."""
        table = self._tables.get(row.get("layer_id", ""))
        column = facet_rows.column_of(row)
        return (table is not None and facet_rows.counted(row) and (column is None or column in table.columns)
                and (not row.get("per") or row["per"]["layer_id"] in self._tables))

    def _left(self, panel: str, row, layer_id: str = "") -> Optional[FrozenSet[int]]:
        """The features the other choices leave to a widget, of its layer or of another one; None: all of them."""
        return self.kept(layer_id or row["layer_id"], self._apart(panel, row))

    def _apart(self, panel: str, row) -> Tuple[str, ...]:
        """The choices a widget is read without: its own, those of the lists under it in its card, and for the card of
        a feature or the results, that of the other one: the line clicked does not leave the list alone."""
        keys = [(panel, row["id"])]
        if row["kind"] == PICK:
            own = [other for (name, _row_id), other in self._rows.items() if name == panel]
            keys += [(panel, other["id"]) for other in under(row, own)]
        elif row["kind"] in CARDS:
            keys += [key for key, other in self._mine.items() if same_choice(row, other)]
        return tuple(self._names[key] for key in dict.fromkeys(keys) if key in self._names)

    def _values(self, row, ids: Optional[FrozenSet[int]]) -> List[Any]:
        column = self._tables[row["layer_id"]].columns[facet_rows.column_of(row)]
        return list(column.values()) if ids is None else [column[key] for key in ids if key in column]

    def features(self, panel: str, row) -> Tuple[int, int]:
        """(the features the other choices leave to a widget, those of its layer)."""
        left, whole = self._left(panel, row), self._tables[row["layer_id"]].ids
        return len(whole if left is None else left), len(whole)

    def bars(self, panel: str, row) -> List[dict]:
        """The bars of a chart: always those of the whole layer, so that a choice moves none, with what the other
        choices leave in each."""
        table = self._tables[row["layer_id"]]
        note = ("bars", facet_rows.column_of(row), row.get("mode"), facet_rows.label_of(row))
        if note not in table.notes:
            table.notes[note] = self._whole_bars(row, table)
        bars, left = [dict(bar) for bar in table.notes[note]], self._left(panel, row)
        if left is not None:
            for bar, count in zip(bars, selected_counts(bars, row["mode"], self._values(row, left))):
                bar["count"] = count
        return bars

    def _whole_bars(self, row, table) -> List[dict]:
        values = self._values(row, None)
        if facet_rows.is_categories(row):
            counts: Dict[Any, int] = {}
            for value in values:
                counts[value] = counts.get(value, 0) + 1
            bars = category_bars(counts.items(), total=len(values))
        else:
            bars = histogram_bars(values)
        label = facet_rows.label_of(row)
        if label is None or label not in table.columns:
            return bars
        column, labels = table.columns[facet_rows.column_of(row)], table.columns[label]
        return label_bars(bars, [(value, labels.get(key)) for key, value in column.items()], row["mode"])

    def figure(self, panel: str, row, picked: Mapping[str, FrozenSet[int]] = MappingProxyType({})
               ) -> facet_rows.Figure:
        """The figure of a stat on what the other choices leave, and on the whole layer.

        Args:
            picked: The features selected by hand in its layer, and in the one it counts by: the figure is theirs.
        """
        table, left = self._tables[row["layer_id"]], self._left(panel, row)
        if picked.get(row["layer_id"]) is not None:
            left = (table.ids if left is None else left) & picked[row["layer_id"]]
        column = facet_rows.column_of(row)
        features = len(table.ids if left is None else left), len(table.ids)
        others = (0, 0)
        if row.get("per"):
            other = self._tables[row["per"]["layer_id"]].ids
            kept = self.kept(row["per"]["layer_id"])
            if picked.get(row["per"]["layer_id"]) is not None:
                kept = (other if kept is None else kept) & picked[row["per"]["layer_id"]]
            others = (len(other if kept is None else kept), len(other))
        note = ("figure", row["aggregate"], column, tuple(row.get("among") or ()), others[1])
        if note not in table.notes:
            values = () if column is None else self._values(row, None)
            table.notes[note] = facet_rows.figure(row, values, values, (features[1],) * 2, (others[1],) * 2)
        whole = table.notes[note]
        if left is None and others[0] == others[1]:
            return whole
        found = facet_rows.figure(row, () if column is None else self._values(row, left), (), features, others)
        return whole._replace(value=found.value, part=found.part)

    def numbers(self, panel: str, row):
        """The numbers under the handles of a range (``read_range``)."""
        return read_range(self._values(row, self._left(panel, row)), row["minimum"], row["maximum"])

    # --- the widgets that choose one feature, or show it -------------------------------

    def _told(self, row, features: Iterable[int], column: Column) -> Dict[int, Any]:
        values = self._tables[row["layer_id"]].columns.get(column)
        return {} if values is None else {feature: values[feature] for feature in features if feature in values}

    def options(self, panel: str, row) -> List[Tuple[Any, Any]]:
        """``[(key, name)]``: what a list can choose, in the order of the names."""
        left = self._left(panel, row)
        left = self._tables[row["layer_id"]].ids if left is None else left
        keys = self._told(row, left, (False, row["key"]))
        names = keys if row["key"] == row["field"] else self._told(row, left, (False, row["field"]))
        found = {key: names.get(feature) for feature, key in keys.items() if key is not None}
        return sorted(found.items(), key=lambda item: in_order(item[1]))

    def dates(self, panel: str, row) -> Optional[Dates]:
        """The bars of a period: those of the whole layer, with what the other choices leave in each; None for a field
        without a date."""
        table, left = self._tables[row["layer_id"]], self._left(panel, row)
        note = ("dates", row["field"])
        if note not in table.notes:
            table.notes[note] = periods.spans(self._values(row, None))
        found = table.notes[note]
        return None if found is None else Dates(found, *periods.count(found, self._values(row, left)))

    def record(self, panel: str, row) -> Optional[Record]:
        """The feature a card shows: the one chosen, else the first of those left, in the order of the results beside
        it or of their names; None for none."""
        table = self._tables[row["layer_id"]]
        keys, names = table.columns[False, row["key"]], table.columns.get((False, row["field"]), {})
        beside = next(((name, other) for (name, _row_id), other in self._mine.items()
                       if other["kind"] == RESULTS and same_choice(row, other)), (panel, dict(
                           row, kind=RESULTS, fields=[], related=None, sort=TITLE, descending=False)))
        order = self._sorted(*beside)[0]
        holder = next((other for other in (row, beside[1]) if other.get("chosen")), None)
        chosen = holder["chosen"][0] if holder is not None else None
        shown = next((feature for feature, key in keys.items() if key == chosen), None) if chosen is not None else None
        if shown is None and chosen is not None:
            # The feature chosen is gone: nothing is left of it but its name, and the way to the others
            first = (keys[order[0]], names.get(order[0])) if order else None
            return Record(chosen, holder.get("name") or chosen, None, [], None, len(order), None, first, [], None,
                          None)
        shown = shown if shown is not None else order[0] if order else None
        if shown is None:
            return None
        place = order.index(shown) if shown in order else None
        near = (None, order[0] if order else None) if place is None else (
            order[place - 1] if place else None, order[place + 1] if place + 1 < len(order) else None)
        step = [(keys[feature], names.get(feature)) if feature is not None else None for feature in near]
        subtitle = table.columns.get((True, row["subtitle"]), {}).get(shown) if row.get("subtitle") else None
        values = [(field, table.columns[False, field].get(shown)) for field in row["fields"]
                  if (False, field) in table.columns]
        linked, count, among = self._linked(panel, row, shown)
        return Record(keys[shown], names.get(shown), subtitle, values, place, len(order), step[0], step[1], linked,
                      count, among)

    def _linked(self, panel: str, row, feature: int) -> Tuple[List[List[Any]], Optional[int], Optional[int]]:
        """The features of the linked layer that belong to one feature, the last ones first, as the other choices leave
        them: what is told of the first ones, how many there are, how many have one of the values asked for."""
        related = row.get("related") or {}
        groups = self._groups(panel, row)
        if groups is None:
            return [], None, None
        found, columns = groups.get(feature, []), self._tables[related["layer_id"]].columns
        shown = [columns.get((False, field), {}) for field in related["fields"]]
        if shown:
            known = [other for other in found if shown[0].get(other) is not None]
            known.sort(key=lambda other: in_order(shown[0].get(other)), reverse=True)
            found = known + [other for other in found if shown[0].get(other) is None]  # without a value: at the end
        among = None
        if related.get("among"):
            wanted, values = set(related["among"]), columns.get((False, related["field"]), {})
            among = sum(values.get(other) in wanted for other in found)
        return [[column.get(other) for column in shown] for other in found[:MOST_LINKED]], len(found), among

    def _groups(self, panel: str, row) -> Optional[Dict[int, List[int]]]:
        """``{feature: its linked features}``, by any of the links between the two layers: the cables that start at a
        structure and those that end there; None without one."""
        related = row.get("related")
        links = [link for link in self._links if related and link.parent == row["layer_id"]
                 and link.child == related["layer_id"]]
        if not links:
            return None
        left = self._left(panel, row, links[0].child)
        found: Dict[int, List[int]] = {}
        for link in links:
            parents, children = (self._tables[layer].columns[False, field] for layer, field in (
                (link.parent, link.parent_field), (link.child, link.child_field)))
            for parent, group in grouped(parents, children, left).items():
                found[parent] = list(dict.fromkeys(found.get(parent, []) + group))
        return found

    def results(self, panel: str, row) -> Results:
        """The features left, sorted; the first ``lines`` of them."""
        order, columns = self._sorted(panel, row)
        keys = self._tables[row["layer_id"]].columns[False, row["key"]]
        return Results([(keys[feature], [column.get(feature) for column in columns])
                        for feature in order[:row["lines"]]], len(order))

    def _sorted(self, panel: str, row) -> Tuple[List[int], List[Mapping[int, Any]]]:
        """The features left, in the order of the results, and what each column tells of them."""
        table, left = self._tables[row["layer_id"]], self._left(panel, row)
        left = table.ids if left is None else left
        keys, related = table.columns[False, row["key"]], row.get("related") or {}
        columns: List[Mapping[int, Any]] = [table.columns.get((False, field), {})
                                            for field in (row["field"], *row["fields"])]
        features = [feature for feature in left if keys.get(feature) is not None]
        if related:
            columns.append(self._linked_counts(panel, row, features))
        place = (0 if row["sort"] == TITLE else len(columns) - 1 if row["sort"] == RELATED
                 else 1 + row["fields"].index(row["sort"]))
        features.sort(key=lambda feature: (in_order(columns[0].get(feature)), feature))
        known = [feature for feature in features if columns[place].get(feature) is not None]
        known.sort(key=lambda feature: in_order(columns[place].get(feature)), reverse=row["descending"])
        told = set(known)
        return known + [feature for feature in features if feature not in told], columns  # without a value: at the end

    def _linked_counts(self, panel: str, row, features: Iterable[int]) -> Dict[int, int]:
        """How many features of the linked layer each one has, those that have one of the values asked for."""
        related, groups = row["related"], self._groups(panel, row)
        if groups is None:
            return {}
        values = self._tables[related["layer_id"]].columns.get((False, related.get("field", "")), {})
        wanted = set(related.get("among") or ())
        return {feature: sum(values.get(other) in wanted for other in groups.get(feature, ())) if wanted
                else len(groups.get(feature, ())) for feature in features}

    def shown(self, panel: str, row) -> Any:
        """The key of the feature the results tell apart: the one of the card beside them, else the one chosen here."""
        card = next((key for key, other in self._mine.items() if other["kind"] == RECORD and same_choice(row, other)),
                    None)
        if card is not None and self.counts(self._mine[card]):
            found = self.record(card[0], self._mine[card])
            return found.key if found is not None else None
        return row["chosen"][0] if row.get("chosen") else None

    def value_counts(self, panel: str, row, values: Sequence[Any]) -> List[int]:
        """How many features each of ``values`` of a list still gives."""
        return facet_rows.value_counts(self._values(row, self._left(panel, row)), values)

    def chosen(self, layer_id: str) -> Optional[FrozenSet[int]]:
        """What the choices that wait for Filter select in a layer, among the features it shows; None for nothing:
        none waits for this layer."""
        kept = self.kept(layer_id) if self._waiting else None
        if kept is None:
            return None
        if kept == self.kept(layer_id, self._waiting) and not any(
                criterion.layer_id == layer_id and criterion.row_id in self._waiting
                for facets in self._facets.values() for criterion in facets.criteria):
            return None
        return kept & self._shown(layer_id)

    def links(self, panel: str) -> List[Follow]:
        """What Filter of a panel adds to the conditions of its widgets, for the layers linked to theirs."""
        facets = self._facets.get(panel)
        return facets.follows(self._unwritten) if facets is not None else []


def read(panels: Sequence[Panel], layer_of: Callable[[str], Any], links_of: Callable[[List[Any]], Sequence[Link]],
         tables: Tables, stamp_of: Callable[[str], Hashable], written: Callable[[dict], bool],
         refused: Callable[[dict, Optional[dict]], bool], beside: Sequence[Panel] = ()) -> Optional[Reading]:
    """What the choices of ``panels`` leave; None when a layer of theirs is filtered by what they intersect: only
    QGIS can say what another place would leave. ``Waits`` while a task reads one of their layers (``Tables``).

    Args:
        panels: One panel, or two that work together.
        layer_of: The vector layer of an id; None for any other.
        links_of: The links between the layers given.
        tables: The layers read so far.
        stamp_of: What tells two states of the data of a layer apart.
        written: ``written(row)``: the filter of its layer holds what a widget asks.
        beside: The other panels of the project: what they choose counts here too, each as its own duo reads it
            (``_subjects``), and what they wrote is told apart as well. Not a duo with a spatial filter applied, nor a
            panel one choice of which cannot be counted here: what these wrote stays part of the filter of each
            layer, and what they still wait for is selected by them alone (``Reading.apart``). A zone of theirs
            that waits for its Filter is read by QGIS as one applied: their duo is not counted either.
        refused: ``refused(row, choice)``: Filter leaves this choice of a chart out (``widget_types.pick_refusal``).
    """
    from ...core.modules.shared_choice import as_read
    from ...core.modules.spatial import acts
    rows: Dict[Key, dict] = {}
    for panel in panels:
        if any(state.get("spatial") for state in panel.applied.values()):
            return None
        for row in as_read(panel.rows):  # a filter that reads the list of its layer acts when the list chooses
            kind = kinds.get(row.get("kind"))
            if kind is None or not row.get("layer_id"):
                continue
            if kind.role == kinds.SPATIAL:
                if row.get("on", True) and acts(row):
                    return None
                continue
            rows[panel.name, row["id"]] = row
    # A duo one panel of which filters by a place, applied or waiting for its Filter, is read by QGIS: what both wrote
    # stays in the filter of each layer. Their own reading says nothing either, so nothing here is taken from them.
    every = list(beside)
    held = {panel.name for panel in every if any(state.get("spatial") for state in panel.applied.values())
            or any(_zone(row) for row in as_read(panel.rows))}
    beside = [panel for panel in every if not held & {panel.name, *panel.duo}]
    own_panels = list(panels)
    picks = {(panel.name, row_id): pick for panel in (*own_panels, *every) for row_id, pick in panel.picks.items()}
    aside = {row["layer_id"] for key, row in rows.items() if not facet_rows.told(row, picks.get(key))}
    own = dict(rows)
    counted = list(own_panels)  # the panels whose choices are counted here; what the others wrote stays in the filters
    for panel in beside:
        found: Optional[Dict[Key, dict]] = {}
        for row in panel.rows:
            key, column = (panel.name, row["id"]), facet_rows.column_of(row)
            if kinds.get(row.get("kind")) is None or not row.get("layer_id") or column is None:
                continue
            told = facet_rows.told(row, picks.get(key))
            # An expression asks nothing of the values read (no test), and they do not tell what it keeps
            if facet_rows.test_of(row, picks.get(key)) is None and told:
                continue
            if row["layer_id"] in aside or not told:
                found = None  # a choice that cannot be counted here
                break
            if layer_of(row["layer_id"]) is None:
                continue  # the points of a cloud, a layer gone: no matter of the features read here
            found[key] = row
        if found is not None:
            counted.append(panel)
            rows.update(found)
    while True:
        wanted: Dict[str, List[Column]] = {}
        for key, row in rows.items():
            if key not in own:
                wanted.setdefault(row["layer_id"], []).append(facet_rows.column_of(row))
            elif row["layer_id"] not in aside:
                wanted.setdefault(row["layer_id"], []).extend(facet_rows.columns_of(row))
                other = facet_rows.linked_to(row)
                if other is not None and other[0] not in aside:
                    wanted.setdefault(other[0], []).extend(other[1])
        layers = {key: layer for key, layer in ((key, layer_of(key)) for key in wanted) if layer is not None}
        links: List[Link] = []
        try:
            links = list(links_of(list(layers.values()))) if len(layers) > 1 else []
        except (AttributeError, RuntimeError, TypeError):
            logger.debug("The links of the layers were not read: each counts by itself", exc_info=True)
        for link in links:
            wanted[link.parent].append((False, link.parent_field))
            wanted[link.child].append((False, link.child_field))
        about = subject_of([(row["layer_id"], facet_rows.chooses_only(row)) for row in own.values()
                            if row["layer_id"] in layers], links)
        read_tables: Dict[str, Table] = {}
        together = 0
        # The layer the duo is about first: it is the last one to count by itself when they are too many together
        for key, layer in sorted(layers.items(), key=lambda item: item[0] != about):
            parts = tuple(part for panel in counted for condition in (panel.applied.get(key) or {}).get("conditions") or ()
                          for part in cut(condition))
            try:
                table = tables.table(layer, parts, [column for column in wanted[key] if _readable(layer, column)],
                                     stamp_of(key), max(MOST_TOGETHER - together, 0) if together else None)
            except (AttributeError, RuntimeError, TypeError, ValueError):
                logger.debug("The values of a layer were not read", exc_info=True)
                table = None
            if table is not None and (not together or together + len(table.ids) <= MOST_TOGETHER):
                together += len(table.ids)
                read_tables[key] = table
        if not read_tables:
            return None
        # A choice of another panel whose layer or field was not read: without it, what that panel wrote on the
        # layers linked to it must stay in their filters, so the layers are read again without that panel, and
        # without the layers it alone asked for
        lost = {key[0] for key, row in rows.items() if key not in own and (
            row["layer_id"] not in read_tables
            or facet_rows.column_of(row) not in read_tables[row["layer_id"]].columns)}
        if not lost:
            break
        counted = [panel for panel in counted if panel.name not in lost]
        rows = {key: row for key, row in rows.items() if key[0] not in lost}
    links = [link for link in links if link.parent in read_tables and link.child in read_tables
             and (False, link.parent_field) in read_tables[link.parent].columns
             and (False, link.child_field) in read_tables[link.child].columns]
    criteria: Dict[str, List[Criterion]] = {panel.name: [] for panel in counted}
    waiting, unwritten, names = set(), set(), {}
    auto = {panel.name for panel in counted if panel.auto}
    for key, row in rows.items():
        table = read_tables.get(row["layer_id"])
        column = facet_rows.column_of(row)
        if table is None or column is None or column not in table.columns:
            continue
        test = facet_rows.test_of(row, picks.get(key))
        if test is None:
            continue
        name = names[key] = "\n".join(key)
        criteria[key[0]].append(Criterion(name, row["layer_id"], frozenset(
            feature for feature, value in table.columns[column].items() if test(value))))
        chart = row["kind"] == facet_rows.CHART
        if key[0] not in auto and (not written(row) or chart and picks.get(key) != row.get("applied_pick")):
            waiting.add(name)
        if chart and refused(row, picks.get(key)):
            unwritten.add(name)
    subject = subject_of([(row["layer_id"], facet_rows.chooses_only(row)) for row in own.values()
                          if row["layer_id"] in read_tables], links)
    subjects = {panel.name: subject for panel in own_panels}
    subjects.update(_subjects([panel for panel in counted if panel.name not in subjects], every, picks, read_tables,
                              links))
    ids = {key: table.ids for key, table in read_tables.items()}
    facets = {name: Facets(ids, links, lambda layer_id, field: read_tables[layer_id].columns[False, field], asked,
                           subjects[name])
              for name, asked in criteria.items() if asked or any(name == panel for panel, _row_id in own)}
    if not facets:
        return None
    # What a panel that is not counted here still waits for is selected by its own reading, or by its expressions
    apart: Set[str] = set()
    for panel in every:
        if panel.auto or any(panel.name == other.name for other in counted):
            continue
        zone_waits = not any(state.get("spatial") for state in panel.applied.values())
        for row in as_read(panel.rows):
            key = (panel.name, row.get("id"))
            if _zone(row):
                if zone_waits:
                    apart.add(row["layer_id"])
                    apart.update(target["layer_id"] for target in row.get("targets") or ()
                                 if isinstance(target, dict) and target.get("layer_id"))
            elif (kinds.get(row.get("kind")) is not None and row.get("layer_id")
                  and facet_rows.test_of(row, picks.get(key)) is not None
                  and (not written(row) or row["kind"] == facet_rows.CHART
                       and picks.get(key) != row.get("applied_pick"))):
                apart.add(row["layer_id"])
    return Reading(facets, read_tables, lambda key: tables.shown(layers[key], stamp_of(key)), frozenset(waiting),
                   frozenset(unwritten), names, rows, links, [panel.name for panel in own_panels], apart)


def _zone(row: Mapping[str, Any]) -> bool:
    """Whether a widget filters by a place, and has one to filter by."""
    from ...core.modules.spatial import acts
    kind = kinds.get(row.get("kind"))
    return bool(kind is not None and kind.role == kinds.SPATIAL and row.get("layer_id") and row.get("on", True)
                and acts(row))


def _subjects(panels: Sequence[Panel], beside: Sequence[Panel], picks: Mapping[Key, dict],
              read_layers: Collection[str], links: Sequence[Link]) -> Dict[str, str]:
    """The layer each of ``panels`` is about: the one its own reading finds among the layers read, with the panel it
    works with among those ``beside``. What a panel writes on the layers linked to its own depends on it: a status of
    the visits hides places in a duo about the places, and none in a duo about the visits."""
    found: Dict[Tuple[str, ...], str] = {}
    subjects = {}
    for panel in panels:
        names = tuple(sorted({panel.name, *panel.duo}))
        if names not in found:
            rows = [(member.name, row) for member in beside if member.name in names for row in member.rows
                    if kinds.get(row.get("kind")) is not None and row.get("layer_id")
                    and kinds.get(row["kind"]).role != kinds.SPATIAL]
            aside = {row["layer_id"] for name, row in rows if not facet_rows.told(row, picks.get((name, row["id"])))}
            found[names] = subject_of([(row["layer_id"], facet_rows.chooses_only(row)) for _name, row in rows
                                       if row["layer_id"] not in aside and row["layer_id"] in read_layers], links)
        subjects[panel.name] = found[names]
    return subjects
