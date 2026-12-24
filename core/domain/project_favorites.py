# -*- coding: utf-8 -*-
"""The favorites of a project as its .qgz carries them (``FilterMate/favorites_backup``), and how they meet the copy
the SQLite of a computer keeps.

Decided 2026-11-24: once a project is saved, its file is the truth for its favorites. A favorite removed or changed on
one computer is removed or changed on every computer that opens the project; the SQLite is a working copy. The usage
of a favorite (how often, when last) belongs to each computer and stays out of the file.

Pure: plain dicts in, plain dicts and text out (the service reads and writes the project).
"""
from __future__ import annotations

import json
import uuid
from typing import Any, Dict, List, Optional, Tuple

SCOPE = "FilterMate"
KEY = "favorites_backup"  # the name of before: operations.py and the Processing algorithm read it
VERSION = "2.0"
LOCAL_ONLY = ("use_count", "last_used_at")

Favorite = Dict[str, Any]


EMPTY = (None, "", [], {})

VOLATILE = ("id", "created_at", "updated_at")


def _portable(favorite: Favorite) -> Favorite:
    """What of a favorite the project carries: no usage, no empty value (the SQLite gives None where a favorite made
    in memory has {}: the same favorite must give the same text)."""
    return {key: value for key, value in favorite.items()
            if key not in LOCAL_ONLY and not any(value is empty or value == empty for empty in EMPTY
                                                 if not isinstance(value, bool))}


def project_payload(favorites: List[Favorite]) -> str:
    """The text written in the project: the same favorites always give the same text, so that writing it only when
    it differs leaves an unchanged project clean."""
    rows = [_portable(favorite) for favorite in favorites]
    rows.sort(key=lambda row: (str(row.get("id") or ""), str(row.get("name") or "")))
    return json.dumps({"version": VERSION, "authoritative": True, "favorites": rows}, ensure_ascii=False,
                      sort_keys=True)


def read_payload(text: Optional[str]) -> Tuple[Optional[List[Favorite]], bool]:
    """The favorites a project carries and whether it is the truth for them; ``(None, False)`` when it carries none
    (a project saved before FilterMate kept favorites in it, or an entry that cannot be read)."""
    if not text:
        return None, False
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return None, False
    if not isinstance(data, dict) or not isinstance(data.get("favorites"), list):
        return None, False
    rows = [{**row, "expression": row.get("expression") or ""}  # NOT NULL in the SQLite
            for row in data["favorites"] if isinstance(row, dict) and row.get("name")]
    return rows, data.get("authoritative") is True


def identity(favorite: Favorite) -> Favorite:
    """What makes two rows the same favorite under two ids: everything the project carries but the id and the
    dates (a copy of the project opened on this computer derives new ids, and another computer stamps its own
    dates, for the same filter)."""
    return {key: value for key, value in _portable(favorite).items() if key not in VOLATILE}


def file_ids(stored: Optional[List[Favorite]]) -> List[str]:
    """The ids a project file carries: what this computer remembers of it, to tell a favorite removed elsewhere from
    one made here and never saved."""
    return sorted({str(row["id"]) for row in stored or [] if row.get("id")})


def same_favorites(one: List[Favorite], other: List[Favorite]) -> bool:
    """Whether two lists hold the same favorites, whatever their ids and their dates."""
    first, second = (sorted(json.dumps(identity(row), sort_keys=True) for row in rows) for rows in (one, other))
    return first == second


def own_id(project_uuid: str, favorite_id: str) -> str:
    """The id a favorite takes in project ``project_uuid`` when another project of this computer has it already (a copy
    of the file): always the same, so that the file of the copy is read again with the rows it gave."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{project_uuid}/{favorite_id}"))


def with_own_ids(project_uuid: str, local: List[Favorite], stored: Optional[List[Favorite]], known: List[str]
                 ) -> Tuple[Optional[List[Favorite]], List[str]]:
    """``(stored, known)`` under the ids this computer gave to the favorites of a copy (``own_id``).

    The file of a copy keeps the ids of the first one until it is saved again. 2026-12-24: read as other favorites, one
    removed from the copy on another computer came back here, as made here and never saved.
    """
    mine = {str(row.get("id")) for row in local}

    def own(favorite_id: Any) -> Any:
        derived = own_id(project_uuid, str(favorite_id))
        return derived if derived in mine and str(favorite_id) not in mine else favorite_id

    if stored is not None:
        stored = [{**row, "id": own(row["id"])} if row.get("id") else row for row in stored]
    return stored, [own(favorite_id) for favorite_id in known]


def reconcile(local: List[Favorite], stored: Optional[List[Favorite]], authoritative: bool,
              known: Optional[List[str]] = None) -> List[Favorite]:
    """The favorites of the project once opened on this computer.

    - No entry in the project: what this computer has.
    - The entry of a saved project (``authoritative``): what the project has, with this computer's usage; plus the
      favorites of this computer the file never had (``known``: the ids of the file when this computer last read or
      saved it), made here and not saved yet (QGIS closed without saving, a project it cannot write). A favorite the
      file had and no longer has was removed elsewhere: it goes.
    - The backup of before (written at the opening, one session late): both, without copies; a favorite of the same
      id, or else of the same name, is kept once, in its newer version, under the id of this computer.
    """
    if stored is None:
        return [dict(row) for row in local]
    by_id = {row.get("id"): row for row in local if row.get("id")}
    if authoritative:
        result = []
        remembered = set(known or [])
        stored_ids = {row.get("id") for row in stored}
        # Favorites made here the file never had (not saved yet, or a project this computer cannot write): they
        # stay, unless a row of the file is the same favorite under another id. A copy of the project opened on
        # this computer derives new ids at the previous opening; without this the stored row and its derived
        # double were both kept and the next sync failed (UNIQUE constraint failed: fm_favorites.id, audit of
        # 2026-11-24 #1). The row of the file then adopts the local one, whose id and usage stay.
        others = [dict(row) for row in local if row.get("id") not in stored_ids]
        unmatched = [row for row in others if row.get("id") not in remembered]
        # Those the file had: removed elsewhere, or there under another id (2026-12-24: the copy of a project takes the
        # ids of the computer that saves it). The row of the file then keeps the usage of this computer.
        gone = [row for row in others if row.get("id") in remembered]
        for row in stored:
            row = dict(row)
            row["id"] = row.get("id") or str(uuid.uuid4())
            mine = by_id.get(row["id"])
            if mine is None:
                match = next((candidate for candidate in unmatched
                              if identity(candidate) == identity(row)), None)
                if match is not None:
                    unmatched.remove(match)
                    result.append(match)
                    continue
                mine = next((candidate for candidate in gone if identity(candidate) == identity(row)), None)
                if mine is not None:
                    gone.remove(mine)
            for key in LOCAL_ONLY:
                if mine is not None and key in mine:
                    row[key] = mine[key]
                else:
                    row.pop(key, None)
            result.append(row)
        result.extend(unmatched)
        return result
    result = [dict(row) for row in local]
    for row in stored:
        index = next((position for position, mine in enumerate(result) if row.get("id") and mine.get("id") == row["id"]),
                     None)
        if index is None:
            index = next((position for position, mine in enumerate(result) if mine.get("name") == row.get("name")),
                         None)
        if index is None:
            row = dict(row)
            row["id"] = row.get("id") or str(uuid.uuid4())
            result.append(row)
            continue
        match = result[index]
        if str(row.get("updated_at") or "") > str(match.get("updated_at") or ""):
            kept = {key: match[key] for key in ("id", *LOCAL_ONLY) if key in match}
            result[index] = {**row, **kept}
    return result
