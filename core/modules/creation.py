# -*- coding: utf-8 -*-
"""The rules of a panel made from the menu of « + » (docs/superpowers/specs/2026-12-22-creation-simplifiee-panneaux-
design.md): « Explore “layer” » makes a panel with one list to choose a feature from, or opens the one the layer has.

Pure: the layers are read by the caller, which gives their names, their fields and how a row finds its layer."""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import profile
from .choosers import PERIOD, PICK, SINGLE
from .model import MAX_TITLE

try:
    from ...filtermate_core.domain.stable_key import looks_like_key_name
except ImportError:  # standalone evaluation imports core/ as its root, unit tests the repository root
    from filtermate_core.domain.stable_key import looks_like_key_name


def _field_named(text: str, fields: Sequence[str]) -> str:
    """``text`` when it names one of ``fields``, bare or between double quotes; "" for an expression."""
    text = (text or "").strip()
    if len(text) >= 2 and text[0] == text[-1] == '"':
        text = text[1:-1].replace('""', '"')
    return text if text in fields else ""


def shown_field(exploring: Dict[str, Any], fields: Sequence[str], label: str, texts: Sequence[str], key: str) -> str:
    """The field the list of a new panel writes its features with: the one EXPLORING shows for the layer when it is a
    field; else the label of the layer; else its first text field; else its key."""
    shown = _field_named(str((exploring or {}).get("single_selection_expression") or ""), fields)
    if shown:
        return shown
    if label and label in fields:
        return label
    return next((field for field in texts if field in fields), "") or key


def exploration_panel(modules: Sequence[Dict[str, Any]], layer_id: str,
                      same_layer: Callable[[Dict[str, Any]], bool]) -> Optional[str]:
    """The panel a layer is explored in: the first, in their order, with a list to choose from on it (``same_layer``
    tells a row of the layer, found again when it was removed and added back). None for none."""
    for module in modules:
        if any(row.get("kind") == PICK and same_layer(row) for row in module.get("rows") or ()):
            return module["id"]
    return None


COPY = "{} (copy)"  # « Duplicate » proposes « X (copy) » (« Autour », 22/12/2026), translated by the dialog
COPY_ROOM = 8  # the characters of the title a copy keeps at least: words that leave fewer say it in English


def _copy_words(words: str) -> str:
    """``words`` when they hold one place for the title, no other brace, and leave the title its room; else
    ``COPY``: the dialog of a copy must open whatever a translation says."""
    rest = words.replace("{}", "", 1) if isinstance(words, str) else "{"
    if "{}" not in words or "{" in rest or "}" in rest or MAX_TITLE - len(rest) < COPY_ROOM:
        return COPY
    return words


def copy_title(modules: Sequence[Dict[str, Any]], title: str, words: str = COPY) -> str:
    """The title proposed for a copy of the panel ``title``: ``words`` around it (« {} (copy) » in the words of the
    user), the title shortened to keep them within ``MAX_TITLE``, then « 2 », « 3 »... after them when taken (case and
    spaces aside, as ``unique_title``): the title is shortened for the number, never the words. A translation that
    lost its place says it in English."""
    words = _copy_words(words)
    rest, title = len(words) - 2, title.strip()
    taken = {str(module.get("title") or "").strip().casefold() for module in modules}
    number = 1
    while True:
        suffix = f" {number}" if number > 1 else ""
        room = max(1, MAX_TITLE - rest - len(suffix))
        proposed = words.format(title[:room].rstrip()) + suffix
        if proposed.casefold() not in taken:
            return proposed
        number += 1


def unique_title(modules: Sequence[Dict[str, Any]], title: str) -> str:
    """``title``, or « title 2 », « title 3 »... when a panel bears it already (case and spaces aside), shortened to
    keep its number within ``MAX_TITLE``."""
    title = title.strip()[:MAX_TITLE]
    taken = {str(module.get("title") or "").strip().casefold() for module in modules}
    if title.casefold() not in taken:
        return title
    number = 2
    while True:
        suffix = f" {number}"
        numbered = title[:MAX_TITLE - len(suffix)].rstrip() + suffix
        if numbered.casefold() not in taken:
            return numbered
        number += 1


def explore_widget(layer_id: str, field: str, key: str) -> Dict[str, Any]:
    """The list of « Explore »: one feature of the layer, written with ``field``, chosen by ``key`` (by the values of
    the field when the layer has no key)."""
    return dict(kind=PICK, layer=layer_id, field=field, key=key or field, mode=SINGLE)


__all__: List[str] = ["shown_field", "exploration_panel", "copy_title", "unique_title", "explore_widget"]


MOST_FIELDS = 30  # the fields « Filter by » lists, then « Other fields… »


def readable_first(names: Sequence[str]) -> Tuple[List[int], int]:
    """The order « Filter by » lists the fields of a layer in: those one reads (a name, a type, a note) in their
    order, then those named like a key (``fid``, ``id``, ``quartier_id``) in theirs. A list that opened on three
    identifiers hid what one filters by (audit of 23/12/2026, B6).

    Args:
        names: The names of the fields, in the order of the layer.

    Returns:
        The indexes of ``names`` in the order to list them, and how many of them come before the first key: 0 for
        a layer of keys alone, which keeps its order.
    """
    keys = [index for index, name in enumerate(names) if looks_like_key_name(name)]
    if len(keys) == len(names):
        return list(range(len(names))), 0
    read = [index for index in range(len(names)) if index not in keys]
    return read + keys, len(read)


def field_widget(layer_id: str, field: Optional[profile.FieldProfile], name: str) -> Dict[str, Any]:
    """The widget « Filter by » adds for field ``name``: a period for days, a range for a number that spans
    something, values to tick for few values read, else « Choose » with no key asked: it then chooses by the values of
    the field when they are few, else by the key of the layer (``chooser_rows._key``), and searches a layer too large
    to read."""
    kind = field.kind if field is not None else profile.OTHER
    if kind == profile.DATE:
        return dict(kind=PERIOD, layer=layer_id, field=name)
    if kind in (profile.INTEGER, profile.REAL) and field.minimum is not None and field.maximum is not None \
            and field.minimum < field.maximum:
        return dict(kind="range", layer=layer_id, field=name)
    if field is not None and profile._choosable(field):
        return dict(kind="values", layer=layer_id, field=name)
    return dict(kind=PICK, layer=layer_id, field=name, mode=SINGLE)


def figures_panel(modules: Sequence[Dict[str, Any]], layer_id: str,
                  same_layer: Callable[[Dict[str, Any]], bool]) -> Optional[str]:
    """The panel of figures of the layer: the first below that chooses with no list (« Choose ») and counts its
    features."""
    for module in modules:
        rows = module.get("rows") or []
        if module.get("place") != "bottom" or any(row.get("kind") == PICK and same_layer(row) for row in rows):
            continue
        if any(row.get("kind") == "stat" and row.get("aggregate") == "count" and same_layer(row) for row in rows):
            return module["id"]
    return None
