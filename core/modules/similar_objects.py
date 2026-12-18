# -*- coding: utf-8 -*-
"""« Similar objects »: the objects of an orthophoto like the one clicked (the duo « Objets » of the mockup of
16/12/2026), found by SAM 2.1, which scores how much each looks like it, or by their colour, which does not; independent
of QGIS and Qt.

A search shows what it found, the most alike first, and Undo leaves it (``SHOWN``). The user then keeps or rejects each
object, and sets the least likeness of those shown: these are the choices of the card. It filters nothing: they take no
step of Undo of their own. « Keep nearby » (``near``, in metres) chooses the features of the layers of its duo near the
objects kept, as a choice made on the map (``map_choice``): that one Filter applies, and Undo takes back.
An object is rejected by its print (:func:`print_of`), so that a choice of an earlier step never falls on another object.
"""
from __future__ import annotations

import math
import zlib
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .map_zone import MAX_TEXT

SIMILAR_OBJECTS = "objects_alike"  # not the name of the tool of the agent that writes them to a layer
LEAST, MOST, STEP = 60, 92, 2  # the slider of the mockup, in percent
# The likeness first set: SIMILAR_APPEARANCE_MIN of segmentation.py (0.68), the cosine chosen on a bench of 2026-11-10
LIKENESS = 68
MAX_FOUND = 24  # objects kept from a search: their pictures are drawn, and they are written in the project
FIELD = ""  # no band: it reads the picture as it is drawn
NEAR = (10, 25, 50)  # « Keep nearby », the distances of the mockup in metres; 0 keeps none
NEAR_FIRST = 25  # what the box of the card sets (the mockup of 16/12/2026)
SHOWN = ("found", "searched_from")  # what a search changes: nothing that Undo takes back
CHOICES = ("likeness", "rejected", "near")  # what the user changes on the card


def _number(value: Any) -> Optional[float]:
    known = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    return float(value) if known else None


def _text(value: Any) -> str:
    return value if isinstance(value, str) and len(value) <= MAX_TEXT else ""


def print_of(wkt: str) -> str:
    """A short print of an object: what a rejection holds."""
    return format(zlib.crc32(wkt.encode("utf-8")), "08x")


def likeness_of(value: Any) -> int:
    """``value`` (percent) on a step of the slider, within it; the first likeness when it is none."""
    number = _number(value)
    if number is None:
        return LIKENESS
    stepped = LEAST + STEP * round((number - LEAST) / STEP)
    return int(min(MOST, max(LEAST, stepped)))


def near_of(value: Any) -> int:
    """``value`` as « Keep nearby » holds it: one of :data:`NEAR`, else 0 (none)."""
    number = _number(value)
    return int(number) if number is not None and number in NEAR else 0


def _found(value: Any, limit: int = MAX_FOUND) -> List[Dict[str, Any]]:
    found: List[Dict[str, Any]] = []
    for entry in value if isinstance(value, (list, tuple)) else ():
        if not isinstance(entry, dict) or not _text(entry.get("wkt")):
            continue
        area, score = _number(entry.get("area")), _number(entry.get("score"))
        found.append({"wkt": entry["wkt"], "area": area if area is None or area >= 0 else None,
                      "score": score if score is None or -1.0 <= score <= 1.0 else None})
        if len(found) >= limit:
            break
    return found


def make_similar_objects(entry: Dict[str, Any], *, likeness: Any = LIKENESS, near: Any = 0, **_args: Any) -> Dict[str, Any]:
    return clean_similar_objects(dict(entry, likeness=likeness, near=near), entry)


def clean_similar_objects(stored: Dict[str, Any], entry: Dict[str, Any]) -> Dict[str, Any]:
    found = _found(stored.get("found"))
    prints = {print_of(item["wkt"]) for item in found}
    rejected = stored.get("rejected")
    rejected = sorted({value for value in rejected if isinstance(value, str) and value in prints}) \
        if isinstance(rejected, (list, tuple)) else []
    return dict(entry, field=FIELD, likeness=likeness_of(stored.get("likeness")), found=found,
                rejected=rejected, searched_from=_text(stored.get("searched_from")),  # a search that found none too
                near=near_of(stored.get("near")))


def summary_similar_objects(row: Dict[str, Any], _share_values: bool) -> Dict[str, Any]:
    return {"likeness": row["likeness"], "found": len(row["found"]), "kept": len(kept(row)),
            "scored": any(item["score"] is not None for item in row["found"]), "near": row.get("near", 0)}


def shown(row: Dict[str, Any]) -> List[Tuple[int, Dict[str, Any]]]:
    """``(index, object)`` of the objects found as alike as the card asks: all of them without a score (the colour)."""
    least = row.get("likeness", LIKENESS) / 100.0 - 1e-9
    return [(index, item) for index, item in enumerate(row.get("found") or ())
            if item.get("score") is None or item["score"] >= least]


def rejected(row: Dict[str, Any], item: Dict[str, Any]) -> bool:
    return print_of(item["wkt"]) in (row.get("rejected") or ())


def kept(row: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The objects shown that the user did not reject: the choice of the card."""
    return [item for _index, item in shown(row) if not rejected(row, item)]


def searched(row: Dict[str, Any], reference: str, found: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """``row`` holding what a search from the object ``reference`` (WKT) found: by score, best first, then in the
    order of the search (nearest first). A rejection of an object found again stays."""
    ranked = sorted(enumerate(_found(list(found)[:MAX_FOUND * 4], MAX_FOUND * 4)),
                    key=lambda pair: (pair[1]["score"] is None, -(pair[1]["score"] or 0.0), pair[0]))
    best = [item for _index, item in ranked[:MAX_FOUND]]  # ranked before cut: the most alike are never left out
    return clean_similar_objects(dict(row, found=best, searched_from=_text(reference)), row)


def toggled(row: Dict[str, Any], index: int) -> Dict[str, Any]:
    """``row`` with the object ``index`` of ``found`` kept again when it was rejected, rejected else."""
    found = row.get("found") or []
    if not 0 <= index < len(found):
        return row
    mark, held = print_of(found[index]["wkt"]), set(row.get("rejected") or ())
    held.symmetric_difference_update({mark})
    return clean_similar_objects(dict(row, rejected=sorted(held)), row)


def with_likeness(row: Dict[str, Any], value: Any) -> Dict[str, Any]:
    return clean_similar_objects(dict(row, likeness=value), row)


def with_near(row: Dict[str, Any], value: Any) -> Dict[str, Any]:
    """``row`` keeping the features within ``value`` metres of its objects (0: none)."""
    return clean_similar_objects(dict(row, near=value), row)


def near_moved(before: Optional[Dict[str, Any]], after: Dict[str, Any]) -> bool:
    """Whether what « Keep nearby » chooses changes from ``before`` to ``after``: its distance, or, while it keeps
    some, the objects kept or the one clicked they were looked for from (another click, even with nothing like it)."""
    if before is None:
        return bool(after.get("near"))
    if before.get("near", 0) != after.get("near", 0):
        return True
    return bool(after.get("near")) and (
        [item["wkt"] for item in kept(before)] != [item["wkt"] for item in kept(after)]
        or before.get("searched_from", "") != after.get("searched_from", ""))


def cleared(row: Dict[str, Any]) -> Dict[str, Any]:
    """``row`` without what a search found (another object clicked, another photo)."""
    return clean_similar_objects(dict(row, found=[], rejected=[], searched_from=""), row)
