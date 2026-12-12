"""Keep the catalogue evidence for resources that QGIS actually opens."""
from __future__ import annotations

import json
from collections import OrderedDict
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit

from ...core.agent.open_data import _metadata, _text, raster_metadata, source_problem

LAYER_PROPERTY = "filtermate/source_metadata"
MAX_CANDIDATES = 256
MAX_SOURCES = 24
_candidates = OrderedDict()
_project = None


def _catalogue_link(value):
    if not isinstance(value, str) or not value.lower().startswith("https://") or source_problem(value, True):
        return ""
    url = urlsplit(value)
    return urlunsplit((url.scheme, url.netloc, url.path, "", ""))


def _source(row):
    fields = ("id", "title", "publisher", "platform", "service", "format", "accessed")
    metadata = row.get("metadata")
    metadata = metadata if isinstance(metadata, dict) else {}
    clean = {key: _text(row[key]) for key in fields if isinstance(row.get(key), str) and row[key].strip()}
    page = _catalogue_link(row.get("page"))
    if page:
        clean["page"] = page
    extras = _metadata(metadata.get("licence"), metadata.get("updated"), metadata.get("start"),
                       metadata.get("end"), metadata.get("bbox"), metadata.get("resolution_metres"))
    if extras:
        clean["metadata"] = extras
    raster = raster_metadata(row.get("raster"))
    if raster:
        clean["raster"] = raster
    return clean


def _cache():
    from qgis.core import QgsProject

    global _project
    project = QgsProject.instance()
    if _project is not project:
        if _project is not None:
            for name in ("cleared", "readProject"):
                try:
                    getattr(_project, name).disconnect(_candidates.clear)
                except (RuntimeError, TypeError):
                    pass
        _candidates.clear()
        _project = project
        project.cleared.connect(_candidates.clear)
        project.readProject.connect(_candidates.clear)
    return _candidates


def remember(platform, base, kind, datasets):
    """Index returned URLs and exact service layer names until the project changes."""
    cache = None
    for dataset in datasets:
        for resource in dataset.get("resources", ()):
            url, typename = resource.get("url"), resource.get("typename")
            if not url and not typename:
                continue
            if cache is None:
                cache = _cache()
            key = (base, typename) if typename else url
            row = _source(dict(dataset, platform=platform, service=kind, format=resource.get("format"),
                               raster=resource.get("raster"), page=dataset.get("page") or (base if typename else "")))
            cache[key] = row
            cache.move_to_end(key)
            if len(cache) > MAX_CANDIDATES:
                cache.popitem(last=False)


def attach(layer, key, *, fallback=None):
    row = _cache().get(key) if _candidates else None
    row = row or fallback
    if row:
        keep(layer, [_source(dict(row, accessed=datetime.now(timezone.utc).isoformat()))])


def keep(layer, sources):
    if sources:
        layer.setCustomProperty(LAYER_PROPERTY, json.dumps(sources[:MAX_SOURCES], ensure_ascii=False))


def sources_of(layer):
    if layer is None:
        return []
    raw = layer.customProperty(LAYER_PROPERTY, "")
    if not isinstance(raw, str) or not raw or len(raw) > 48_000:
        return []
    try:
        rows = json.loads(raw)
    except (ValueError, RecursionError):
        return []
    if not isinstance(rows, list):
        return []
    cleaned = [_source(row) for row in rows[:MAX_SOURCES] if isinstance(row, dict)]
    return [row for row in cleaned if row.get("id")]
