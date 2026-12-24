# -*- coding: utf-8 -*-
"""A label and what it says, in one sentence of the language of the user.

« Places: Défiltrer », « Sur la carte: 24 », « Filters: Filtre appliqué » were read in a French dock (audit of
23/12/2026, A9): the title of a panel, of a row or of a layer was joined in code to a text with « : », the colon
glued the English way, where the catalogue writes « Places : Défiltrer » with a non-breaking space. The two parts
are now joined by one sentence of the catalogue, « {label}: {text} », that each language writes its own way.

The keys that do what a button does are written after the first line of its tooltip (``with_keys``): eight
shortcuts, two of them said on screen (same audit, A12).
"""
from typing import Any

from qgis.PyQt.QtCore import QCoreApplication

PATTERN = "{label}: {text}"
# The keys of the dock (FilterMateDockWidget.keyboard_shortcuts_for), as Qt reads them: said where they are bound.
UNDO_KEYS, REDO_KEYS = "Ctrl+Z", "Ctrl+Y"
EDIT_KEYS = "Ctrl+Shift+E"
NEXT_TAB_KEYS, PREVIOUS_TAB_KEYS = "Ctrl+PgDown", "Ctrl+PgUp"
RELOAD_KEYS = "F5"


def _tr(text: str) -> str:
    return QCoreApplication.translate("FilterMate", text)


def labelled(label: Any, text: Any) -> str:
    """``label`` and what it says: « Places: Unfilter » in English, « Places : Défiltrer » in French."""
    pattern = _tr("{label}: {text}")
    if not isinstance(pattern, str) or "{label}" not in pattern or "{text}" not in pattern:
        pattern = PATTERN  # no catalogue (a unit test), or a translation that lost a name
    try:
        return pattern.format(label=label, text=text)
    except (KeyError, IndexError, ValueError):
        return PATTERN.format(label=label, text=text)


def keys_said(keys: str) -> str:
    """``keys`` (« Ctrl+Z ») the way the system of the user writes them (« ⌘Z » on a Mac, the names of the keys in
    the language of Qt); as given without Qt (a unit test)."""
    try:
        from qgis.PyQt.QtGui import QKeySequence
        said = QKeySequence(keys).toString(QKeySequence.SequenceFormat.NativeText)
    except Exception:  # noqa: BLE001 — a stand-in of Qt, a binding without the enum: the keys as they are bound
        return keys
    return said if isinstance(said, str) and said else keys


def with_keys(tip: Any, keys: str) -> str:
    """``tip`` with the keys that do the same, after its first line: « Undo: Filter (Ctrl+Z) »."""
    first, line, rest = str(tip).partition("\n")
    return f"{first} ({keys_said(keys)}){line}{rest}"
