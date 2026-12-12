"""Bibliographic references pinned explicitly to the open QGIS project."""
from __future__ import annotations

import json

from ...core.agent.library import MAX_BYTES, MAX_ENTRIES, reference
from .recipes_store import SCOPE

KEY = "agent_references"


def read(project):
    raw, found = project.readEntry(SCOPE, KEY, "")
    if not found or len(raw) > MAX_BYTES:
        return []
    try:
        rows = json.loads(raw)
    except (ValueError, RecursionError):
        return []
    if not isinstance(rows, list):
        return []
    refs = []
    for row in rows[:MAX_ENTRIES]:
        try:
            refs.append(reference(row))
        except ValueError:
            continue
    return refs


def pin(project, value):
    row = reference(value)
    rows = [item for item in read(project) if item["url"] != row["url"]]
    raw = json.dumps([*rows, row], ensure_ascii=False)
    if len(rows) >= MAX_ENTRIES or len(raw) > MAX_BYTES:
        raise ValueError("The project reference list is full")
    project.writeEntry(SCOPE, KEY, raw)
    return row
