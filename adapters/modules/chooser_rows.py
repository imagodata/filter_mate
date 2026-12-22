# -*- coding: utf-8 -*-
"""What a widget that chooses one feature, or shows it, is made with (``core/modules/choosers.py``): its key, its
fields, the layer linked to it, checked against the layers of the project."""
from __future__ import annotations

from typing import Any, Callable, Dict, Iterable, List, Mapping

from qgis.core import QgsExpression

from ...core.modules.choosers import (
    CHOOSE_ONE, LEAST_LINES, MAX_AMONG, MOST_LINES, PERIOD, PICK, RECORD, RELATED, RESULTS, TITLE, FieldWords,
)
from ...core.modules.errors import WidgetError
from ..agent.agent_widgets import quote_field
from . import links

# QVariant (Qt 5) and QMetaType (Qt 6) numbers of a date, and of a date and time.
DAY_TYPES = (14, 16)
MOMENT_TYPES = (15, 16)  # a time, a date and time: each file writes them its own way, no list of values finds them
SORTS = {"title": TITLE, "related": RELATED, TITLE: TITLE, RELATED: RELATED}
FIRST_FIELDS = 5  # of a card made without saying which ones


def _type(field: Any) -> int:
    kind = field.type()
    return int(getattr(kind, "value", kind))


def holds_days(field: Any) -> bool:
    return _type(field) in DAY_TYPES


def field_words(layer: Any, names: Iterable[str]) -> Dict[str, FieldWords]:
    """``{field: how it is named, whether it holds days}``: the name its form gives it."""
    fields, found = layer.fields(), {}
    for name in names:
        index = fields.lookupField(name)
        if index >= 0:
            found[name] = FieldWords(layer.attributeDisplayName(index) or name, holds_days(fields.at(index)))
    return found


def _spelled(layer: Any, names: Iterable[Any]) -> List[str]:
    """The fields as the layer spells them."""
    fields, found = layer.fields(), []
    for name in names:
        index = fields.lookupField(name) if isinstance(name, str) else -1
        if index < 0:
            raise WidgetError(f"No field {name!r} in {layer.name()!r}: see describe_layer.")
        found.append(fields.at(index).name())
    return found


def _few_values(layer: Any, index: int) -> bool:
    """Whether the values of a field are few enough, each in several features, to be what a list chooses: the
    districts written on the places, not the names of the places."""
    count = layer.featureCount()
    values = layer.uniqueValues(index, 51)
    return len(values) <= 50 and 2 * len(values) <= count


def _related(asked: Any, layer: Any, resolve: Callable[[str], Any], project: Any) -> Dict[str, Any]:
    if not isinstance(asked, Mapping):
        raise WidgetError("related takes the linked layer, its fields to show, and the field and values to count.")
    other = resolve(str(asked.get("layer") or asked.get("layer_id") or ""))
    # ``held``: the widget had it already (its form says so): it keeps it while the relation is away
    if not asked.get("held") and not any(link.parent == layer.id() and link.child == other.id()
                                         for link in links.between([layer, other], project)):
        raise WidgetError(f"Nothing links {other.name()!r} to {layer.name()!r}: add a relation to the project first.")
    found = dict(layer_id=other.id(), layer_name=other.name(), fields=_spelled(other, asked.get("fields") or ()))
    if asked.get("field"):
        found["field"] = _spelled(other, [asked["field"]])[0]
        found["among"] = list(asked.get("among") or ())[:MAX_AMONG]
    if asked.get("title"):
        found["title"] = str(asked["title"])
    return found


def options(kind: str, layer: Any, field: str, args: Mapping[str, Any], resolve: Callable[[str], Any],
            project: Any) -> Dict[str, Any]:
    """The arguments of ``make_pick``, ``make_period``, ``make_record`` or ``make_results``.

    Args:
        args: As asked: ``key`` ("" for the one of the layer, the field itself to choose a value), ``fields``,
            ``subtitle``, ``related``, ``sort``, ``descending``, ``lines``.
        resolve: The layer of an id or of a name.
    """
    index = layer.fields().lookupField(field) if field else -1
    if index < 0:
        raise WidgetError("This widget needs a field.")
    if kind == PERIOD:
        if not holds_days(layer.fields().at(index)):
            raise WidgetError("A period needs a field of dates.")
        return {}
    found: Dict[str, Any] = _order(layer, args) if kind == RESULTS else {}
    if kind in CHOOSE_ONE:
        found["key"] = _key(kind, layer, index, args.get("key") or "")
    if kind == PICK:
        # One or several, and what « Change to » keeps of the values ticked (``row_shape.described``)
        found.update({name: args[name] for name in ("mode", "chosen", "name", "expression") if args.get(name)})
        return found
    if args.get("fields") is not None:
        found["fields"] = _spelled(layer, args["fields"])
    elif kind == RECORD:
        found["fields"] = [item.name() for item in layer.fields() if item.name() not in (field, found["key"])
                           ][:FIRST_FIELDS]
    if args.get("related"):
        found["related"] = _related(args["related"], layer, resolve, project)
    subtitle = str(args.get("subtitle") or "").strip() if kind == RECORD else ""
    if subtitle:
        if layer.fields().lookupField(subtitle) >= 0:
            subtitle = quote_field(_spelled(layer, [subtitle])[0])
        if QgsExpression(subtitle).hasParserError():
            raise WidgetError("The subtitle is not a valid expression.")
        found["subtitle"] = subtitle
    return found


def _order(layer: Any, args: Mapping[str, Any]) -> Dict[str, Any]:
    """How the results are sorted and how many lines they show, as asked: nothing is guessed from a value of another
    kind (« false » is not no)."""
    found: Dict[str, Any] = {}
    sort = args.get("sort")
    if sort:
        # A field shown, were it named « title »; else the names of the features, or what is linked to them
        shown = args.get("fields") or ()
        found["sort"] = _spelled(layer, [sort])[0] if sort in shown or sort not in SORTS else SORTS[sort]
    if args.get("descending") is not None:
        if not isinstance(args["descending"], bool):
            raise WidgetError("descending is true or false.")
        found["descending"] = args["descending"]
    if args.get("lines") is not None:
        lines = args["lines"]
        if isinstance(lines, bool) or not isinstance(lines, int) or not LEAST_LINES <= lines <= MOST_LINES:
            raise WidgetError(f"lines is a whole number from {LEAST_LINES} to {MOST_LINES}.")
        found["lines"] = lines
    return found


def _key(kind: str, layer: Any, index: int, asked: str) -> str:
    """The key a widget chooses by: the one asked for, the values of the field when they are few, the unique key."""
    from ..qgis.source_capability_probe import key_field_is_unique, stable_key_for_layer
    fields = layer.fields()
    name = fields.at(index).name()
    if asked:
        key = _spelled(layer, [asked])[0]
        if _type(fields.at(fields.lookupField(key))) in MOMENT_TYPES:
            raise WidgetError(f"{key!r} holds a time: a list cannot choose by it. Take a period for its days.")
        # By the value of its own field, a list chooses every feature that has it; any other key names one feature
        if (kind != PICK or key != name) and key_field_is_unique(layer, key) is False:
            raise WidgetError(f"Several features of {layer.name()} have the same {key!r}: it cannot tell one of them.")
        return key
    by_value = _type(fields.at(index)) not in MOMENT_TYPES
    if kind == PICK and by_value and _few_values(layer, index):
        return name
    key = stable_key_for_layer(layer)
    if key.is_field:
        return key.name
    if kind == PICK and by_value:
        return name
    raise WidgetError(f"{layer.name()} has no unique key field: its features cannot be chosen one by one.")
