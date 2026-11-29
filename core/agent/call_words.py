# -*- coding: utf-8 -*-
"""The arguments of a tool call in words, for the question that asks the user about it (2026-11-29).

Until then a call without wording of its own showed its arguments as JSON in the card of the permissions:
``{"source_layer": "Urumea", "target_layers": ["Bâtiments"], "predicates": ["Intersect"], "buffer": 500}``.

The user approves what the card shows, so nothing is left out here: every argument is written, as its name and
its value, but those the caller says are already told (the layers of the title, an argument it worded itself).
A value that could be read as something else keeps the marks of JSON: a text that holds the separator of the
arguments or begins or ends with a space, a list whose items hold a comma, anything with a structure.
Pure: no QGIS.
"""
from __future__ import annotations

import json
from typing import Any, Collection, List, Mapping

SEPARATOR = " · "
_MARK = SEPARATOR.strip()


def plain_number(value) -> str:
    """A number as a person writes it: 500 for 500.0, 0.5 for 0.5."""
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    return str(value)


def _plain_text(value: str) -> bool:
    """Whether a text reads as itself among the arguments: it cannot pass for two of them, nor hide its spaces."""
    return bool(value) and value == value.strip() and _MARK not in value


def plain_value(value: Any, yes: str = "Yes", no: str = "No") -> str:
    """A value of an argument without the marks of JSON when it reads the same without them: a text, a list of
    plain values with commas between, yes or no for a boolean. Anything else stays JSON: its marks are what tells
    where it begins and ends (an object, a list of objects, a text with the separator in it)."""
    if isinstance(value, bool):
        return yes if value else no
    if isinstance(value, (int, float)):
        return plain_number(value)
    if isinstance(value, str) and _plain_text(value):
        return value
    if isinstance(value, (list, tuple)) and value and all(
            (isinstance(item, (int, float)) and not isinstance(item, bool))
            or (isinstance(item, str) and _plain_text(item) and "," not in item) for item in value):
        return ", ".join(plain_value(item, yes, no) for item in value)
    return json.dumps(value, ensure_ascii=False, default=str)


def named_arguments(arguments: Any, told: Collection[str] = (), yes: str = "Yes", no: str = "No") -> List[str]:
    """``name value`` for each argument of a call, in the order of the call: all of them but those in ``told`` and
    those that hold nothing (None, an empty text, list or object). A name is written with spaces for its
    underscores."""
    if not isinstance(arguments, Mapping):
        return []
    parts = []
    for name, value in arguments.items():
        if name in told or value is None or (isinstance(value, (str, list, tuple, dict)) and not value):
            continue
        parts.append(f"{str(name).replace('_', ' ')} {plain_value(value, yes, no)}")
    return parts
