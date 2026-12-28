"""Own the FilterMate/modules project entry, independently of the agent's widget store."""
from __future__ import annotations

import json
from typing import Any, Dict, FrozenSet, List, Sequence, Set

from qgis.core import QgsProject, QgsVectorLayer

from ...core.modules import map_zone, model
from ...core.modules.map_zone import MAP_ZONE
from ...core.modules.widget_types import CLOUD_READ, NO_FEATURES, RASTER_KINDS
from ..qgis.point_cloud_capability import is_point_cloud_layer, is_raster_layer
from .layout_store import own_write

SCOPE, KEY = "FilterMate", "modules"
# « Filter directly », one option for the whole dock (ui/controllers/native_direct.py): kept with the project, so that a
# project shared is opened again as it was left
DIRECT = "filter_directly"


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


_RETIRED: Set[str] = set()


def retired() -> FrozenSet[str]:
    """The ids of the panels that left a project since QGIS started: a new panel takes none of them, for an Undo of the
    agent brings its panels back under their ids (``adapters/agent/turn_effects.py``). Those of a project closed since
    only make the numbers longer."""
    return frozenset(_RETIRED)


def retire(before: Sequence[Dict[str, Any]], after: Sequence[Dict[str, Any]]) -> None:
    """The panels ``before`` that ``after`` has not left the project."""
    _RETIRED.update({module["id"] for module in before} - {module["id"] for module in after})


def write_modules(modules: Sequence[Dict[str, Any]], project=None) -> bool:
    """Return whether the entry changed; recheck its version on every write, including removal."""
    project = _project(project)
    current, version = _read(project)
    if version > model.VERSION or list(modules) == current:
        return False
    stored, _found = project.readEntry(SCOPE, KEY, "")
    panels, rows = model.unread(stored)  # what this version cannot read stays as it was written
    retire(current, modules)
    with own_write():
        if panels or any(module["id"] in rows for module in modules):
            kept = [dict(module, rows=module["rows"] + rows.get(module["id"], []))
                    for module in model.stored_modules(modules)] + panels
            least = model.VERSION if len(kept) > model.FIRST_MAX else model.FIRST_VERSION
            return bool(project.writeEntry(SCOPE, KEY, json.dumps(
                {"version": max(version, least), "modules": kept}, ensure_ascii=False, sort_keys=True,
                allow_nan=False)))
        if modules:
            return bool(project.writeEntry(SCOPE, KEY, model.dumps(modules)))
        return bool(project.removeEntry(SCOPE, KEY))


def direct(project=None, modules=None) -> bool:
    """Whether each choice filters at once in the dock (« Filter directly »): what every panel does (``auto``), and
    EXPLORING beside FILTERING. A project of before, which has no entry for it: on when one of its panels filtered by
    itself (``modules``, those of the project when not given), read only."""
    project = _project(project)
    on, found = project.readBoolEntry(SCOPE, DIRECT, False)
    if found:
        return bool(on)
    return any(module.get("auto") for module in (_read(project)[0] if modules is None else modules))


def set_direct(on: bool, project=None) -> bool:
    """« Filter directly » on or off for the dock of ``project``, written either way: what a panel says of itself no
    longer counts then. Whether the project took it."""
    project = _project(project)
    with own_write():
        return bool(project.writeEntry(SCOPE, DIRECT, bool(on)))


def with_direct(modules: Sequence[Dict[str, Any]], on: bool) -> List[Dict[str, Any]]:
    """``modules``, each one filtering by itself (``auto``) as « Filter directly » of the dock says (``direct``): one
    truth for the dock, whatever a panel was given (an agent, a session undone, a version of before)."""
    return [module if bool(module.get("auto")) == bool(on) else
            dict(module, auto=True) if on else {key: value for key, value in module.items() if key != "auto"}
            for module in modules]


def add_module(module: Dict[str, Any], project=None) -> bool:
    """Write ``module`` last of the panels of ``project``, the others as their entry holds them: a panel this version
    cannot read, or a row of one, stays as it was written (``write_modules`` writes the panels it reads).

    Returns:
        Whether the panels read then are those read before and ``module``.
    """
    project = _project(project)
    stored, _found = project.readEntry(SCOPE, KEY, "")
    current, version = model.parse(stored)
    if version > model.VERSION:
        return False
    wanted = model.with_module(current, module)
    try:
        value = json.loads(stored, parse_constant=model._invalid_constant) if version else None
    except (ValueError, RecursionError):
        value = None
    with own_write():
        if isinstance(value, dict) and isinstance(value.get("modules"), list):
            kept = value["modules"] + model.stored_modules(wanted[-1:])
            least = model.VERSION if len(kept) > model.FIRST_MAX else model.FIRST_VERSION
            written = project.writeEntry(SCOPE, KEY, json.dumps(
                dict(value, version=max(value["version"], least), modules=kept),
                ensure_ascii=False, sort_keys=True, allow_nan=False))
        else:
            written = project.writeEntry(SCOPE, KEY, model.dumps(wanted))
    return bool(written) and _read(project)[0] == wanted


def _takes(kind, layer, row=None) -> bool:
    """Whether a row of this kind reads ``layer``: a vector layer; a point cloud or a raster for a range, a list and
    a zone drawn on the map (the zone of the one it was drawn for: ``map_zone.reads``); a raster alone for the figures
    of a zone, a cloud alone for a section."""
    if isinstance(layer, QgsVectorLayer):
        return layer.isValid() and kind not in NO_FEATURES
    cloud = is_point_cloud_layer(layer)
    if kind == MAP_ZONE and not map_zone.reads(row or {}, cloud):
        return False
    return (kind in CLOUD_READ and cloud or kind in RASTER_KINDS and is_raster_layer(layer)) and layer.isValid()


def layer_of(row_or_target: Dict[str, Any], project=None):
    """Resolve the valid layer of a row by id, then by name only when the name is unambiguous: a vector layer, or a
    point cloud or a raster for the rows that take one (``CLOUD_READ``, ``RASTER_KINDS``; a target of a spatial filter
    has no kind)."""
    if not isinstance(row_or_target, dict):
        return None
    project = _project(project)
    layer_id, name = row_or_target.get("layer_id"), row_or_target.get("layer_name")
    kind = row_or_target.get("kind")
    layer = project.mapLayer(layer_id) if isinstance(layer_id, str) and layer_id else None
    if _takes(kind, layer, row_or_target):
        return layer
    if not isinstance(name, str) or not name:
        return None
    matches = project.mapLayersByName(name)
    return matches[0] if len(matches) == 1 and _takes(kind, matches[0], row_or_target) else None


GONE, UNREAD = "gone", "unread"


def layer_state(row_or_target: Dict[str, Any], project=None) -> str:
    """How the layer of a row (or of a target of a spatial filter) stands: "" when it is read (``layer_of``) or when
    the row names none, ``UNREAD`` when a layer of the project bears its id or its name and is not the one read (a
    source that does not answer, a name several layers bear), ``GONE`` when none does (26/12/2026: a PostGIS that
    is down was told as a layer taken out of the project)."""
    if not isinstance(row_or_target, dict):
        return ""
    layer_id, name = row_or_target.get("layer_id"), row_or_target.get("layer_name")
    layer_id = layer_id if isinstance(layer_id, str) else ""
    name = name if isinstance(name, str) else ""
    if not (layer_id or name) or layer_of(row_or_target, project) is not None:
        return ""
    project = _project(project)
    there = (layer_id and project.mapLayer(layer_id) is not None) or (name and project.mapLayersByName(name))
    return UNREAD if there else GONE
