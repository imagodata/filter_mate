# -*- coding: utf-8 -*-
"""The row of one field in describe_layer, as short as it can be (token diet, lot 3, 2026-11-16)."""
from typing import Any, Dict


def field_row(name: str, type_name: str, alias: str, filterable: bool, avoid: str = "",
              origin: str = "") -> Dict[str, Any]:
    """Return {name, type}, plus the alias only when there is one, filterable only when it is false and avoid only when
    the field is worth no widget, origin only for a virtual or joined field.

    Args:
        name: the field name.
        type_name: the type of the field, as QGIS names it.
        alias: the alias of the field, empty when it has none.
        filterable: false for a virtual or joined field, which the SQL of the source cannot test.
        avoid: ``technical``, ``empty``, ``constant`` or ``url`` (core/modules/profile.flaw): no chart, list or name
            on it, a web address in the fields of a card only; empty for a field worth one.
        origin: ``virtual`` or ``joined``, why the field is not filterable; empty for another one.
    """
    row: Dict[str, Any] = {"name": name, "type": type_name}
    if alias:
        row["alias"] = alias
    if not filterable:
        row["filterable"] = False
    if origin:
        row["origin"] = origin
    if avoid:
        row["avoid"] = avoid
    return row
