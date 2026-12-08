"""The state of a layer before a panel filtered it, and what a pass or Unfilter starts from. Pure: no Qt, no QGIS."""
from typing import Mapping, Optional, Tuple

from ..agent.widgets import conjuncts, recomposed
from .cross import fingerprint


def _before_it(current: str, entry: Mapping, words: Optional[str]) -> str:
    """The subset the layer had before the panel wrote ``entry``: the ``base`` it kept, or for an entry of 5.1.5 that
    has none, nothing (a spatial pass replaced the filter) or the filter without the conditions of the panel.

    ``words`` is the filter in the words the widgets wrote it with, when the provider rewrote it (else ``current``).
    """
    if isinstance(entry.get("base"), str):
        return entry["base"]
    if entry.get("spatial") or not entry.get("conditions"):
        return ""
    # An older panel stored whole conditions ("a" >= 1 AND "a" <= 2), the filter holds them one by one.
    parts = [part for condition in entry.get("conditions", ()) for part in conjuncts(condition)]
    return recomposed(current if words is None else words, parts, ())


def starting_subset(current: str, entry: Optional[Mapping], words: Optional[str] = None) -> Tuple[str, bool]:
    """``(subset a pass starts from, changed since)`` for a layer whose subset is ``current`` and that the panel
    filtered before (``entry`` of ``applied``): the state before the panel while the layer still carries what the panel
    wrote, ``current`` (and True) once something else changed it."""
    if not entry:
        return current, False
    if fingerprint(current) != entry["print"]:
        return current, True
    return _before_it(current, entry, words), False


def unfilter_subset(current: str, entry: Mapping, words: Optional[str] = None) -> Optional[str]:
    """The subset Unfilter writes into a layer filtered by the panel; None when it changed since (left as is)."""
    subset, changed = starting_subset(current, entry, words)
    return None if changed else subset
