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
from typing import Any, Callable, Dict, FrozenSet, Hashable, Iterable, List, Mapping, NamedTuple, Optional, Sequence, \
    Tuple

from qgis.core import (
    QgsExpression, QgsExpressionContext, QgsExpressionContextUtils, QgsFeatureRequest, QgsVectorLayer,
)

from ...core.agent.widgets import conjuncts, recomposed
from ...core.modules import facet_rows, kinds, periods
from ...core.modules.choosers import CARDS, PICK, RECORD, RELATED, RESULTS, TITLE, same_choice, under
from ...core.modules.facet_rows import Column
from ...core.modules.facets import Criterion, Facets, Follow, Link, ancestors, crossed, grouped, in_order, subject_of
from ...core.modules.selection_summary import selected_counts
from ...core.agent.widgets import category_bars, histogram_bars, label_bars, read_range
from ..agent import agent_widgets

logger = logging.getLogger("FilterMate.Modules")

Key = Tuple[str, str]  # (panel, widget)
MOST_TABLES = 12
MOST_LINKED = 3  # the features linked to the one a card shows, told one by one
# Their features keep their ids in a copy of the layer; elsewhere an id may be given as the features are met.
_STEADY = ("ogr", "spatialite", "memory")
_STEADY_KEYS = ("int2", "int4", "serial", "smallint", "integer")


class Table:
    """The values of a layer, by feature: those of the filter ``base``.

    Attributes:
        exact: The features the panels filtered out are there too. Else the copy could not be read, and ``ids`` are
            those the layer shows now.
    """

    __slots__ = ("base", "stamp", "ids", "columns", "exact", "notes")

    def __init__(self, base: str, stamp: Hashable, exact: bool) -> None:
        self.base, self.stamp, self.exact = base, stamp, exact
        self.ids: Optional[FrozenSet[int]] = None
        self.columns: Dict[Column, Dict[int, Any]] = {}
        self.notes: Dict[Hashable, Any] = {}  # what was worked out on the whole table: the bars of a chart


@lru_cache(maxsize=128)
def _cut(text: str) -> Tuple[str, ...]:
    """``conjuncts``: a filter on the keys of a linked layer is long, and read at each click."""
    return tuple(conjuncts(text))


@lru_cache(maxsize=64)
def _without(text: str, parts: Tuple[str, ...]) -> str:
    """The filter ``text`` without the conditions ``parts`` of the panels, wherever they still stand."""
    return recomposed(text, parts, ())


def _keeps_ids(layer) -> bool:
    """Whether a feature has the same id in a copy of ``layer``."""
    provider = layer.providerType()
    if provider in _STEADY:
        return True
    if provider != "postgres":
        return False
    keys = layer.primaryKeyAttributes()
    return len(keys) == 1 and layer.fields().at(keys[0]).typeName().lower() in _STEADY_KEYS


def _stored(layer, column: Column) -> bool:
    """Whether the values of ``column`` only change with the layer: not an expression, a join or a virtual field."""
    expression, name = column
    if expression:
        return False
    fields = layer.fields()
    index = fields.lookupField(name)
    origin = fields.fieldOrigin(index) if index >= 0 else None
    return origin is not None and int(getattr(origin, "value", origin)) in (1, 3)


def _read(layer, columns: Sequence[Column], most: int) -> Optional[Dict[Column, Dict[int, Any]]]:
    """The values of ``columns`` in one pass over ``layer``; without a column, its features alone (under None)."""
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
            context = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(layer))
            context.setFields(fields)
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
    found: Dict[Any, Dict[int, Any]] = {column: {} for column, _read_one in readers} or {None: {}}
    count = 0
    for feature in layer.getFeatures(request):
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


class Tables:
    """The layers read, kept from one click to the next while their data, and what filters them besides the panels
    that read them, stay."""

    def __init__(self) -> None:
        self._kept: "OrderedDict[Tuple[str, Tuple[str, ...]], Table]" = OrderedDict()
        self._shown: Dict[str, Tuple[Hashable, FrozenSet[int]]] = {}
        self._fresh: set = set()  # the (table, column) that change without a word, read since ``turn``

    def turn(self) -> None:
        """Another refresh: the values of an expression or of a join are read again."""
        self._fresh.clear()

    def forget(self) -> None:
        self._kept.clear()
        self._shown.clear()
        self._fresh.clear()

    def table(self, layer, parts: Tuple[str, ...], columns: Iterable[Column], stamp: Hashable) -> Optional[Table]:
        """``layer`` without the conditions ``parts``, with the values of ``columns``; None when it is not read: a web
        service, too many features, a field it no longer has."""
        from ..public_api.introspection import MAX_STAT_FEATURES, _refuse_web_service
        from ..qgis.feature_count import features_to_read
        text = agent_widgets.filter_of(layer)
        base = _without(text, parts) if parts else text
        key = (layer.id(), _cut(base))
        table = self._kept.get(key)
        if table is not None and (table.stamp != stamp or not table.exact and base != text):
            del self._kept[key]  # its data changed; or read without what the filter of then was hiding
            table = None
        columns = list(dict.fromkeys(columns))
        missing = [column for column in columns if table is None or column not in table.columns
                   or not _stored(layer, column) and (key, column) not in self._fresh]
        if table is None or missing or table.ids is None:
            try:
                _refuse_web_service(layer)
            except ValueError:
                return None
            count = features_to_read(layer)
            if isinstance(count, int) and count > MAX_STAT_FEATURES:
                return None
            table = self._filled(layer, base, text, missing, stamp, table, MAX_STAT_FEATURES)
            if table is None:
                return None
            self._kept[key] = table
            self._fresh.update((key, column) for column in missing)
        self._kept.move_to_end(key)
        while len(self._kept) > MOST_TABLES:
            self._kept.popitem(last=False)
        return table

    def _filled(self, layer, base, text, missing, stamp, table, most) -> Optional[Table]:
        source, exact = layer, True
        if base != text:
            source = _copy_of(layer, base) if not layer.isEditable() and _keeps_ids(layer) else None
            exact = source is not None
            source = layer if source is None else source
        read = _read(source, missing, most)
        if read is None:
            return None
        ids = frozenset(next(iter(read.values())))
        if source is not layer and not self.shown(layer, stamp) <= ids:
            logger.debug("The copy of %s does not name its features as it does", layer.name())
            exact, read = False, _read(layer, missing, most)
            if read is None:
                return None
            ids = frozenset(next(iter(read.values())))
        if table is None or table.ids != ids:
            if table is not None and any(column not in read for column in table.columns):
                # Its features changed without a signal: what was read before is not theirs
                read = _read(source if exact else layer, list(dict.fromkeys([*table.columns, *missing])), most)
                if read is None:
                    return None
                ids = frozenset(next(iter(read.values())))
            table = Table(base, stamp, exact)
            table.ids = ids
        table.columns.update((column, values) for column, values in read.items() if column is not None)
        if any(column is not None for column in read):
            table.notes.clear()
        return table

    def shown(self, layer, stamp: Hashable) -> FrozenSet[int]:
        """The features ``layer`` shows now, with its filter."""
        key = (layer.subsetString() or "", stamp)
        held = self._shown.get(layer.id())
        if held is None or held[0] != key:
            while len(self._shown) >= MOST_TABLES:
                self._shown.pop(next(iter(self._shown)))
            held = self._shown[layer.id()] = (key, frozenset(layer.allFeatureIds()))
        return held[1]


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
    on each layer."""

    name: str
    rows: Sequence[Dict[str, Any]]
    picks: Mapping[str, dict]
    applied: Mapping[str, Mapping[str, Any]]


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
    """

    def __init__(self, facets: Mapping[str, Facets], tables: Mapping[str, Table],
                 shown: Callable[[str], FrozenSet[int]], waiting: FrozenSet[str], unwritten: FrozenSet[str],
                 names: Mapping[Key, str], rows: Mapping[Key, dict] = MappingProxyType({}),
                 links: Sequence[Link] = ()) -> None:
        self._facets, self._tables, self._shown = dict(facets), dict(tables), shown
        self._waiting, self._unwritten, self._names = waiting, unwritten, dict(names)
        self._rows, self._links = dict(rows), tuple(links)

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

    def exact(self, layer_id: str) -> bool:
        return self._tables[layer_id].exact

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
            keys += [key for key, other in self._rows.items() if same_choice(row, other)]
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
        beside = next(((name, other) for (name, _row_id), other in self._rows.items()
                       if other["kind"] == RESULTS and same_choice(row, other)), (panel, dict(
                           row, kind=RESULTS, fields=[], related=None, sort=TITLE, descending=False)))
        order = self._sorted(*beside)[0]
        chosen = row["chosen"][0] if row.get("chosen") else None
        shown = next((feature for feature, key in keys.items() if key == chosen), None) if chosen is not None else None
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
            found = sorted(found, key=lambda other: in_order(shown[0].get(other)), reverse=True)
        among = None
        if related.get("among"):
            wanted, values = set(related["among"]), columns.get((False, related["field"]), {})
            among = sum(values.get(other) in wanted for other in found)
        return [[column.get(other) for column in shown] for other in found[:MOST_LINKED]], len(found), among

    def _groups(self, panel: str, row) -> Optional[Dict[int, List[int]]]:
        """``{feature: its linked features}``; None without a link between the two layers."""
        related = row.get("related")
        link = next((link for link in self._links if related and link.parent == row["layer_id"]
                     and link.child == related["layer_id"]), None)
        if link is None:
            return None
        left = self._left(panel, row, link.child)
        parents, children = (self._tables[layer].columns[False, field] for layer, field in (
            (link.parent, link.parent_field), (link.child, link.child_field)))
        return grouped(parents, children, left)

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
        card = next((key for key, other in self._rows.items() if other["kind"] == RECORD and same_choice(row, other)),
                    None)
        if card is not None and self.counts(self._rows[card]):
            found = self.record(card[0], self._rows[card])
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
         refused: Callable[[dict], bool]) -> Optional[Reading]:
    """What the choices of ``panels`` leave; None when a layer of theirs is filtered by what they intersect: only
    QGIS can say what another place would leave.

    Args:
        panels: One panel, or two that work together.
        layer_of: The vector layer of an id; None for any other.
        links_of: The links between the layers given.
        tables: The layers read so far.
        stamp_of: What tells two states of the data of a layer apart.
        written: ``written(row)``: the filter of its layer holds what a widget asks.
        refused: ``refused(row)``: Filter leaves the choice of this chart out (``widget_types.pick_refusal``).
    """
    from ...core.modules.spatial import chooses
    rows: Dict[Key, dict] = {}
    for panel in panels:
        if any(state.get("spatial") for state in panel.applied.values()):
            return None
        for row in panel.rows:
            kind = kinds.get(row.get("kind"))
            if kind is None or not row.get("layer_id"):
                continue
            if kind.role == kinds.SPATIAL:
                if row.get("on", True) and chooses(row):
                    return None
                continue
            rows[panel.name, row["id"]] = row
    picks = {(panel.name, row_id): pick for panel in panels for row_id, pick in panel.picks.items()}
    aside = {row["layer_id"] for key, row in rows.items() if not facet_rows.told(row, picks.get(key))}
    wanted: Dict[str, List[Column]] = {}
    for row in rows.values():
        if row["layer_id"] not in aside:
            wanted.setdefault(row["layer_id"], []).extend(facet_rows.columns_of(row))
            other = facet_rows.linked_to(row)
            if other is not None and other[0] not in aside:
                wanted.setdefault(other[0], []).extend(other[1])
    layers = {key: layer for key, layer in ((key, layer_of(key)) for key in wanted) if layer is not None}
    links = [link for link in (links_of(list(layers.values())) if len(layers) > 1 else ())]
    for link in links:
        wanted[link.parent].append((False, link.parent_field))
        wanted[link.child].append((False, link.child_field))
    read_tables: Dict[str, Table] = {}
    for key, layer in layers.items():
        parts = tuple(part for panel in panels for condition in (panel.applied.get(key) or {}).get("conditions") or ()
                      for part in _cut(condition))
        try:
            table = tables.table(layer, parts, wanted[key], stamp_of(key))
            if table is None:  # perhaps for one field it no longer has: the others are read
                fields = layer.fields()
                table = tables.table(layer, parts, [column for column in wanted[key]
                                                    if not column[0] and fields.lookupField(column[1]) >= 0],
                                     stamp_of(key))
        except (AttributeError, RuntimeError, TypeError, ValueError):
            logger.debug("The values of a layer were not read", exc_info=True)
            table = None
        if table is not None:
            read_tables[key] = table
    if not read_tables:
        return None
    links = [link for link in links if link.parent in read_tables and link.child in read_tables
             and (False, link.parent_field) in read_tables[link.parent].columns
             and (False, link.child_field) in read_tables[link.child].columns]
    criteria: Dict[str, List[Criterion]] = {panel.name: [] for panel in panels}
    waiting, unwritten, names = set(), set(), {}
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
        if not written(row) or chart and picks.get(key) != row.get("applied_pick"):
            waiting.add(name)
        if chart and refused(row):
            unwritten.add(name)
    subject = subject_of([(row["layer_id"], facet_rows.chooses_only(row)) for row in rows.values()
                          if row["layer_id"] in read_tables], links)
    ids = {key: table.ids for key, table in read_tables.items()}
    facets = {name: Facets(ids, links, lambda layer_id, field: read_tables[layer_id].columns[False, field], asked, subject)
              for name, asked in criteria.items()}
    return Reading(facets, read_tables, lambda key: tables.shown(layers[key], stamp_of(key)), frozenset(waiting),
                   frozenset(unwritten), names, rows, links)
