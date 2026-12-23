"""Compile an enabled tab to the steps of its pass (field conditions and spatial filters), without QGIS."""
from dataclasses import dataclass, field
import json
from typing import Optional, Sequence, Tuple, Union

from . import kinds
from .cross import fingerprint
from .shared_choice import as_read, read
from .spatial import SPATIAL, acts, replacing, takes_over


@dataclass(frozen=True)
class FieldStep:
    """A condition of a field widget, written to the subset string of its layer."""

    layer_id: str
    condition: str
    row_id: str = field(default="", compare=False)  # the widget that writes it: what the pass says of it


@dataclass(frozen=True)
class SpatialStep:
    """A spatial filter that chooses source features: the row is run by the native engine."""

    row: dict


Step = Union[FieldStep, SpatialStep]


@dataclass(frozen=True)
class Plan:
    cross: tuple  # always empty: no stored row has the role cross since a 5.1.5 list opens as a spatial filter
    conditions: dict
    layers: tuple
    spatial: tuple = ()  # the rows of the spatial steps


def _ordered(rows, order):
    if order is None:
        return list(rows)
    order = list(order)
    first = {row_id: index for index, row_id in reversed(list(enumerate(order)))}
    return sorted(rows, key=lambda row: first.get(row.get("id"), len(order)))  # stable: the others keep their order


def steps(module, quote_field, quote_value, *, order: Optional[Sequence[str]] = None,
          quote_value_for_layer=None) -> Tuple[Step, ...]:
    """The steps of the pass of a panel: its active widgets that filter, in the order they run.

    Args:
        module: The panel.
        quote_field: Quotes a field name for the expression of a field condition.
        quote_value: Quotes a value for the expression of a field condition.
        order: The ids of the rows in the order the panel shows them. Rows it does not name follow, in the order
            of the panel; None is the order of the panel.
        quote_value_for_layer: Optional resolver of a value-quoting function by layer id, for mixed subset dialects.
            Without it, every field condition uses ``quote_value``.

    Returns:
        A FieldStep for a field widget with a condition (a chart with the choice it applied), a SpatialStep for a
        spatial filter that chooses features (keys chosen with their field, or an expression that selects): an empty
        choice is no step. The row of a SpatialStep is the filter as its panel runs it (``shared_choice.read``): with
        a list on its layer in the panel, it chooses by what the list chooses, written with ``quote_field`` and
        ``quote_value``, never with the quotes of a layer: the engine reads its features by a QGIS expression.
    """
    found = []
    for row in _ordered(module["rows"], order):
        kind = kinds.get(row.get("kind"))
        if kind is None or not row.get("on", True):
            continue
        if kind.role == kinds.SPATIAL:
            row = read(row, module["rows"], quote_field, quote_value)
            if acts(row):
                found.append(SpatialStep(row))
        elif kind.role in kinds.FILTERS and kind.condition is not None:
            quote = quote_value_for_layer(row["layer_id"]) if quote_value_for_layer is not None else quote_value
            condition = kind.condition(row, quote_field, quote)
            if condition:
                found.append(FieldStep(row["layer_id"], condition, row.get("id", "")))
    return tuple(found)


def plan(module, quote_field, quote_value):
    spatial, conditions, layers = [], {}, []
    for step in steps(module, quote_field, quote_value):
        if isinstance(step, FieldStep):
            conditions.setdefault(step.layer_id, []).append(step.condition)
            layers.append(step.layer_id)
        else:
            spatial.append(step.row)
            layers.extend(target["layer_id"] for target in step.row["targets"])
            if step.row.get("filter_source", True):
                layers.append(step.row["layer_id"])
    layers.extend(module.get("applied", {}))
    return Plan((), {key: tuple(value) for key, value in conditions.items()}, tuple(dict.fromkeys(layers)),
                tuple(spatial))


_DISPLAY_ONLY = ("id", "title", "icon", "layer_name", "display", "on", "collapsed", "show_title", "card")


def _criteria(rows):
    """The rows without their display metadata, their targets reduced to what filters."""
    result = [{key: value for key, value in row.items() if key not in _DISPLAY_ONLY} for row in rows]
    for row in result:
        row["targets"] = [{"layer_id": target["layer_id"], "centroid": target.get("centroid", False)}
                          for target in row["targets"]]
    return result


def settings(module):
    """Fingerprint effective criteria, excluding display metadata and indicator rows."""
    prepared = plan(module, json.dumps, json.dumps)
    conditions = {key: sorted(value) for key, value in prepared.conditions.items()}
    return fingerprint(json.dumps(dict(cross=_criteria(prepared.cross), conditions=conditions,
                                       **({"spatial": _criteria(prepared.spatial)} if prepared.spatial else {})),
                                  sort_keys=True))


def last_spatial(module, order: Optional[Sequence[str]] = None, quote_field=json.dumps, quote_value=json.dumps
                 ) -> Optional[dict]:
    """The spatial filter whose step runs last in the pass of ``module`` (« Follow the choice » goes to its choice).

    Args:
        module: The panel, as its pass ran.
        order: The ids of its rows in the order the panel shows them, as for ``steps``.
        quote_field: Quotes a field name, as for ``steps``: those of QGIS where the choice of the row is read in its
            layer, since a filter that reads the list of its layer chooses by an expression written with them.
        quote_value: Quotes a value, likewise.

    Returns:
        The row, as its panel runs it; None when no spatial filter of the panel chooses features.
    """
    found = [step.row for step in steps(module, quote_field, quote_value, order=order)
             if isinstance(step, SpatialStep)]
    return found[-1] if found else None


def _filtered(rows) -> set:
    """The layers the widgets of ``rows`` can filter: that of each condition, the targets of a spatial filter and its
    source when it filters it too."""
    found = set()
    for row in as_read(rows):
        if not row.get("on", True) or not kinds.filters(row.get("kind")):
            continue
        if kinds.get(row.get("kind")).role in (kinds.SPATIAL, kinds.CROSS):
            found.update(target.get("layer_id") for target in row.get("targets") or () if isinstance(target, dict))
            if row.get("filter_source", True):
                found.add(row.get("layer_id"))
        else:
            found.add(row.get("layer_id"))
    found.discard(None)
    return found


def follows(rows, others) -> bool:
    """Whether a spatial filter of ``rows`` reads its features from a layer the widgets of ``others`` filter, without
    filtering that layer itself (``filter_source`` false) nor any layer they filter: its pass goes after theirs, from
    what they keep, and again after each of them (the duo « around » of 2026-12-18: a choice above, the layers around
    it below). One that filters its source (the default of the editor and of create_widget) would write over their
    conditions there, and one that shares its targets with them takes them over: either goes first
    (``spatial.takes_over``). One that reads the list of its layer leaves its source to the list
    (``shared_choice.read``): it follows as well.

    Args:
        rows: The rows of a panel.
        others: The rows of the panel it works with.
    """
    filtered = _filtered(others)
    return any(row.get("kind") == SPATIAL and row.get("on", True) and acts(row) and row.get("layer_id") in filtered
               and not row.get("filter_source", True)
               and not filtered & {target.get("layer_id") for target in row.get("targets") or ()
                                   if isinstance(target, dict)}
               for row in as_read(rows))


def replaces_on(rows, others) -> bool:
    """Whether a spatial filter of ``rows`` that is on and acts replaces (« — ») the filter of a layer the widgets of
    ``others`` filter: a target, or its source when it filters it (``spatial.replacing``). Its pass, run after theirs,
    takes their conditions off there: when a gesture asks both, theirs goes again after it
    (``ModulesController.ask_moved``). An operator adds to what they hold: nothing to write again.

    Args:
        rows: The rows of a panel.
        others: The rows of a panel whose pass went before.
    """
    filtered = _filtered(others)
    for row in as_read(rows):
        if row.get("kind") != SPATIAL or not row.get("on", True) or not acts(row):
            continue
        source_replaced, targets_replaced = replacing(row)
        targets = {target.get("layer_id") for target in row.get("targets") or () if isinstance(target, dict)}
        if targets_replaced and targets & filtered:
            return True
        if source_replaced and row.get("filter_source", True) and row.get("layer_id") in filtered:
            return True
    return False


def pass_order(names: Sequence[str], rows) -> list:
    """The order of the passes of the panels ``names`` of one gesture (``rows``: their rows by name). A spatial filter
    that takes its targets over goes first, the conditions of the others are then added to it; one that reads what
    another of them keeps goes after it (``follows``). The others keep their order.
    """
    def key(name):
        return (any(follows(rows[name], rows[other]) for other in names if other != name), not takes_over(rows[name]))
    return sorted(names, key=key)
