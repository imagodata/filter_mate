# -*- coding: utf-8 -*-
"""Why what a layer shows since Filter is not exactly what was asked, said beside its count.

2026-12-27: a distance drawn in EPSG:3857 is short by a third at 45° of latitude, a selected feature that cannot be read
is left out... and the numbers of the result were written as exact ones. A count that has a note is said « ≈ », as the
ones PostgreSQL estimates (``feature_count.Estimate``), and its tooltip says the note.

A filter task gives its notes to ``FilterEngineTask._note_result(why, layer_ids)``, from its worker; ``finished()``
hands them to :func:`note_result`. What sets a filter elsewhere calls :func:`note_result` itself. Who writes a count
asks :func:`result_note`.

2026-12-28: a note is kept in the layer, as the settings of FilterMate are, and is saved with its project: opened again,
the layer has the same filter and the same features. It is written when a filter is set only, which changes the project
already. The sentence stays in the language it was written in.

Main thread, but for :func:`approximate_distance_text`.
"""
import hashlib
import json
import re
from typing import Any, List, Tuple

from qgis.PyQt.QtCore import QCoreApplication

NOTES = "filterMate/result_notes"  # of a layer: [[the length of a filter, its digest, the note]], the last filter first
MOST_NOTES = 20  # of a layer, for as many steps of Undo


def _tr(text: str) -> str:
    return QCoreApplication.translate("DockChrome", text)


def _digest(expression: str) -> str:
    """A filter may be a megabyte of numbers: the layer keeps this of it."""
    return hashlib.sha256(expression.encode("utf-8", "replace")).hexdigest()


def _notes_of(layer: Any) -> List[Tuple[int, str, str]]:
    try:
        return [(int(length), str(digest), str(why)) for length, digest, why in json.loads(layer.customProperty(NOTES))]
    except (AttributeError, TypeError, ValueError):  # none; or not what is written here
        return []


def _holds(held: str, length: int, digest: str) -> bool:
    """The filter ``held`` is the one noted, or combines it, in parentheses, with others: « (old) AND (new) »."""
    if len(held) == length:
        return _digest(held) == digest
    return any(held[start.end() + length:start.end() + length + 1] == ")"
               and _digest(held[start.end():start.end() + length]) == digest for start in re.finditer(r"\(", held))


def note_result(layer: Any, expression: str, why: str) -> None:
    """``expression``, the filter ``layer`` is given, does not keep exactly what was asked: ``why``, a sentence for the
    user, "" when it does. It is said as long as the filter of the layer holds it: combined with another it still
    counts, and it comes back with Undo."""
    known = _notes_of(layer)
    this = (len(expression), _digest(expression))
    notes = [note for note in known if note[:2] != this]
    if expression and why:
        notes.insert(0, (*this, why))
    if notes and notes != known:
        layer.setCustomProperty(NOTES, json.dumps(notes[:MOST_NOTES], ensure_ascii=False))
    elif known and not notes:
        layer.removeCustomProperty(NOTES)


def result_note(layer: Any) -> str:
    """Why the features ``layer`` shows are not exactly those asked; "" when nothing was noted of its filter."""
    notes = _notes_of(layer)
    held = (layer.subsetString() or "") if notes else ""
    if not held:
        return ""
    said = [line for length, digest, why in notes if _holds(held, length, digest) for line in why.split("\n")]
    return "\n".join(dict.fromkeys(said))


def approximate_distance_text(crs: Any, ground: Tuple[float, float]) -> str:
    """``ground``: the least and the most metres on the ground of 1 m drawn in ``crs`` (crs_utils.approximate_ground)."""
    least, most = (round(100 * metres) for metres in ground)
    return _tr("Approximate distance: 100 m measured in {0} are {1} m on the ground here.").format(
        crs.authid() or crs.description(), most if least == most else f"{least}–{most}")
