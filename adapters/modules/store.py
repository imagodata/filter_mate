"""Own the FilterMate/modules project entry, independently of the agent's widget store."""
from __future__ import annotations

from typing import Any, Dict, List, Sequence

from qgis.core import QgsProject, QgsVectorLayer

from ...core.modules import model
from .layout_store import own_write

SCOPE, KEY = "FilterMate", "modules"


def _project(project):
    return QgsProject.instance() if project is None else project


def _read(project):
    stored, _found = project.readEntry(SCOPE, KEY, "")
    return model.parse(stored)


def read_modules(project=None) -> List[Dict[str, Any]]:
    """Read tabs without rewriting their entry or marking the project dirty."""
    return _read(_project(project))[0]


def writable(project=None) -> bool:
    """A project from a newer tab format must never be downgraded by this version."""
    return _read(_project(project))[1] <= model.VERSION


def write_modules(modules: Sequence[Dict[str, Any]], project=None) -> bool:
    """Return whether the entry changed; recheck its version on every write, including removal."""
    project = _project(project)
    current, version = _read(project)
    if version > model.VERSION or list(modules) == current:
        return False
    with own_write():
        if modules:
            return bool(project.writeEntry(SCOPE, KEY, model.dumps(modules)))
        return bool(project.removeEntry(SCOPE, KEY))


def layer_of(row_or_target: Dict[str, Any], project=None):
    """Resolve a valid vector layer by id, then by name only when the name is unambiguous."""
    if not isinstance(row_or_target, dict):
        return None
    project = _project(project)
    layer_id, name = row_or_target.get("layer_id"), row_or_target.get("layer_name")
    layer = project.mapLayer(layer_id) if isinstance(layer_id, str) and layer_id else None
    if isinstance(layer, QgsVectorLayer) and layer.isValid():
        return layer
    if not isinstance(name, str) or not name:
        return None
    matches = project.mapLayersByName(name)
    if len(matches) == 1:
        layer = matches[0]
        if isinstance(layer, QgsVectorLayer) and layer.isValid():
            return layer
    return None
