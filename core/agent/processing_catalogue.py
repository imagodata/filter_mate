"""Search over an immutable snapshot of the QGIS Processing registry."""
from __future__ import annotations

import re
from typing import Dict, Iterable, List

from .preoffer import plain

MAX_PAGE = 50
STATUSES = ("unchecked", "eligible", "unavailable", "obsolete")
GEOMETRIES = ("point", "line", "polygon", "vector", "raster", "table", "mesh", "pointcloud", "file", "number")
_ACCESS_WORDS = re.compile(r"\b(?:isochron\w*|iso[ -]?areas?|service areas?|aires? de desserte|"
                           r"zones? accessibles?|accessibility|accessibilite|desserte|reachability)\b")


def _words(text: str) -> str:
    return " ".join(re.findall(r"\w+", plain(text)))


def _score(row: Dict, query: str, terms: str, accessibility: bool) -> int:
    if not terms:
        return 1
    if plain(row["id"]) == query:
        return 1000
    attrs = [row["id"], row["name"], row["group"], row["provider_name"], *row["keywords"]]
    haystack = _words(" ".join(attrs))
    name = _words(row["name"])
    if name == terms:
        return 100
    if terms in name:
        return 75
    if accessibility and (_ACCESS_WORDS.search(haystack) or "serviceareafrom" in haystack):
        return 60
    if all(word in haystack for word in terms.split()):
        return 25
    return 0


def matching(rows: Iterable[Dict], query: str, provider: str = "", geometry: str = "", status: str = "",
             include_hidden: bool = True) -> List[Dict]:
    """Return records in a deterministic order, with an exact id first."""
    query = plain(query.strip())
    terms = _words(query)
    accessibility = bool(_ACCESS_WORDS.search(terms))
    scored = []
    for row in rows:
        if provider and row["provider"] != provider:
            continue
        if geometry and not any(output["geometry"] == geometry for output in row["outputs"]):
            continue
        if status and row["status"] != status:
            continue
        if not include_hidden and (row["hidden"] or row["deprecated"]):
            continue
        score = _score(row, query, terms, accessibility)
        if score:
            scored.append((score, row))
    scored.sort(key=lambda result: (-result[0], result[1]["id"]))
    return [row for _score_value, row in scored]
