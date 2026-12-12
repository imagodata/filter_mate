"""Bibliographic references pinned explicitly to the open QGIS project."""
from __future__ import annotations

import json
from datetime import date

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
            refs.append(reference(row, include_review=True))
        except ValueError:
            continue
    return refs


def pin(project, value):
    row = reference(value)
    rows = read(project)
    for existing in rows:
        if existing.get("review") and {key: value for key, value in existing.items() if key != "review"} == row:
            return existing
    updated = [item for item in rows if item["url"] != row["url"]]
    _write(project, [*updated, row])
    return row


def mark_reviewed(project, url):
    rows = read(project)
    entry = next((item for item in rows if item["url"] == url), None)
    if entry is None:
        raise ValueError("This reference is unavailable in the project")
    entry["review"] = {"method": "manual", "date": date.today().isoformat()}
    _write(project, rows)
    return entry


def _write(project, rows):
    raw = json.dumps(rows, ensure_ascii=False)
    if len(rows) > MAX_ENTRIES or len(raw) > MAX_BYTES:
        raise ValueError("The project reference list is full")
    project.writeEntry(SCOPE, KEY, raw)
