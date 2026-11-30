# -*- coding: utf-8 -*-
"""The part of JSON Schema the tool catalog uses, to check what a model sends.

The plugin has no dependency (no pydantic, no jsonschema inside QGIS), and a
model's arguments are untrusted input. Unknown keywords are ignored.
"""
from __future__ import annotations

import json
import math
import re
from typing import Any, Dict, List

_MAX_REPORTED = 10
_MAX_EXACT_INT = 2 ** 53  # a float beyond this is not a meaningful integer
# A number written as a JSON number, nothing around it: "5", "-2", "0.5", "1e3" (not "05", " 5", "5 m", "").
_INTEGER_TEXT = re.compile(r"-?(?:0|[1-9][0-9]{0,15})")
_NUMBER_TEXT = re.compile(r"-?(?:0|[1-9][0-9]{0,15})(?:\.[0-9]{1,16})?(?:[eE][+-]?[0-9]{1,3})?")


def _finite_float(value: Any) -> bool:
    return isinstance(value, float) and math.isfinite(value)


def _matches_type(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    if isinstance(value, bool):  # bool is an int in Python, never a number in JSON
        return False
    if expected == "integer":
        return isinstance(value, int) or (_finite_float(value) and value.is_integer() and abs(value) <= _MAX_EXACT_INT)
    if expected == "number":
        return isinstance(value, int) or _finite_float(value)
    return True


def _check(value: Any, schema: Dict[str, Any], path: str, errors: List[str]) -> None:
    if "anyOf" in schema:
        for option in schema["anyOf"]:
            attempt: List[str] = []
            _check(value, option, path, attempt)
            if not attempt:
                break
        else:
            kinds = [option.get("type", "?") for option in schema["anyOf"]]
            errors.append(f"{path}: expected one of {kinds}")
            return

    expected = schema.get("type")
    if expected is not None:
        options = expected if isinstance(expected, list) else [expected]
        if not any(_matches_type(value, option) for option in options):
            errors.append(f"{path}: expected {'/'.join(options)}")
            return
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: expected one of {schema['enum']}")
    if "const" in schema and value != schema["const"]:
        errors.append(f"{path}: expected {schema['const']!r}")

    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            errors.append(f"{path}: too short")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errors.append(f"{path}: too long (at most {schema['maxLength']} characters)")
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        if isinstance(value, float) and not math.isfinite(value):  # isfinite overflows on a huge int
            errors.append(f"{path}: not a finite number")
            return
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: below the minimum {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{path}: above the maximum {schema['maximum']}")
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            errors.append(f"{path}: must be above {schema['exclusiveMinimum']}")
        if "exclusiveMaximum" in schema and value >= schema["exclusiveMaximum"]:
            errors.append(f"{path}: must be below {schema['exclusiveMaximum']}")
    elif isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errors.append(f"{path}: needs at least {schema['minItems']} item(s)")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append(f"{path}: at most {schema['maxItems']} item(s)")
        items = schema.get("items")
        if isinstance(items, dict):
            for index, item in enumerate(value):
                _check(item, items, f"{path}[{index}]", errors)
    elif isinstance(value, dict):
        properties = schema.get("properties", {})
        for name in schema.get("required", ()):
            if name not in value:
                errors.append(f"{path}.{name}: required")
        extra = schema.get("additionalProperties", True)
        for name, item in value.items():
            if name in properties:
                _check(item, properties[name], f"{path}.{name}", errors)
            elif extra is False:
                errors.append(f"{path}.{name}: unknown argument")
            elif isinstance(extra, dict):
                _check(item, extra, f"{path}.{name}", errors)


def validate(value: Any, schema: Dict[str, Any]) -> List[str]:
    """Problems of ``value`` against ``schema``, the first ones only; empty when it is valid."""
    errors: List[str] = []
    try:
        _check(value, schema, "$", errors)
    except (TypeError, AttributeError, KeyError, RecursionError):  # a schema from elsewhere that makes no sense
        return ["$: these arguments cannot be checked"]
    return errors[:_MAX_REPORTED]


def _options(schema: Dict[str, Any]) -> List[Dict[str, Any]]:
    """``schema`` and the schemas of its ``anyOf``: each says one type a value may have."""
    return [schema] + [option for option in schema.get("anyOf", ()) if isinstance(option, dict)]


def _kinds(option: Dict[str, Any]) -> List[str]:
    expected = option.get("type")
    return list(expected) if isinstance(expected, list) else [expected]


def _from_text(text: str, schema: Dict[str, Any]) -> Any:
    """What ``text`` writes, when ``schema`` expects that in place of a text and ``text`` is nothing else: a JSON array
    whose items are all valid (``'["a", "b"]'``), an integer (``"5"``), a number (``"0.5"``). None otherwise."""
    for option in _options(schema):
        kinds = _kinds(option)
        if "array" in kinds and text.startswith("["):
            try:
                value = json.loads(text)
            except (ValueError, RecursionError):
                continue
            items = option.get("items")
            if isinstance(value, list) and not validate(value, {"type": "array", "items": items if isinstance(items, dict) else {}}):
                return value
        if "integer" in kinds and _INTEGER_TEXT.fullmatch(text):
            return int(text)
        if "number" in kinds and _NUMBER_TEXT.fullmatch(text):
            number = int(text) if _INTEGER_TEXT.fullmatch(text) else float(text)
            if not isinstance(number, float) or math.isfinite(number):
                return number
    return None


def _branch(schema: Dict[str, Any], key: str) -> Any:
    """What ``key`` (``properties`` of an object, ``items`` of an array) says in ``schema``, or in the first option of its
    ``anyOf`` that says it: ``{"anyOf": [{"type": "object", "properties": ...}, {"type": "null"}]}``."""
    for option in _options(schema):
        if isinstance(option.get(key), dict):
            return option[key]
    return None


def _coerced(value: Any, schema: Any) -> Any:
    if not isinstance(schema, dict):
        return value
    if isinstance(value, str):
        if not validate(value, schema):  # a text the schema takes stays a text
            return value
        if any("string" in _kinds(option) for option in _options(schema)):
            return value  # a text refused for its length, its pattern or its values: a text all the same
        converted = _from_text(value, schema)
        return value if converted is None else converted
    if isinstance(value, dict):
        properties = _branch(schema, "properties")
        if properties is None:
            return value
        changed = {name: _coerced(item, properties.get(name)) for name, item in value.items()}
        return changed if any(changed[name] is not item for name, item in value.items()) else value
    if isinstance(value, list):
        items = _branch(schema, "items")
        if items is None:
            return value
        changed_items = [_coerced(item, items) for item in value]
        return changed_items if any(new is not old for new, old in zip(changed_items, value)) else value
    return value


def coerced(value: Any, schema: Dict[str, Any]) -> Any:
    """``value`` with the texts ``schema`` refuses where it expects an array or a number, and that write exactly one, as
    that array or number: a model writes ``"limit": "5"``, or a list of layers as the JSON text of the list
    (2026-11-30). Nothing else is guessed: not ``""`` as 0, ``"5 m"`` as 5, ``"yes"`` as true, a lone name as a list of
    one. ``value`` itself when nothing changes, so a caller can tell; a copy otherwise (``value`` is never modified)."""
    try:
        return _coerced(value, schema)
    except (TypeError, AttributeError, KeyError, RecursionError):  # a schema from elsewhere that makes no sense
        return value
