# -*- coding: utf-8 -*-
"""The layers the user protected from the agent, kept in the project file by their ids.

The agent reads them, uses them as a source, zooms to them, but never changes them (core/agent/permissions.py):
not in the chat, not in a recipe.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Sequence

from qgis.core import QgsProject, QgsProviderRegistry

from ...core.export.target_guard import same_file

SCOPE = "FilterMateAgent"
KEY = "protected_layers"


def read_ids(project=None, strict: bool = False) -> List[str]:
    """The ids kept in the project. An entry that cannot be read (cut, not a list of texts) raises ValueError when
    ``strict`` (what the agent is refused by), and reads as what it holds of ids otherwise (what the settings show).
    """
    project = project or QgsProject.instance()
    stored, _found = project.readEntry(SCOPE, KEY, "")
    try:
        value = json.loads(stored) if stored else []
    except (ValueError, RecursionError):
        value = None
    readable = isinstance(value, list) and all(isinstance(item, str) for item in value)
    if strict and not readable:
        raise ValueError("the layers protected from the agent cannot be read in this project")
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def write_ids(ids: Sequence[str], project=None) -> None:
    """Keep ``ids`` in the project, saved with it; nothing written when nothing changes, an entry that cannot be read
    written again."""
    project = project or QgsProject.instance()
    wanted = sorted(set(ids))
    try:
        current = sorted(read_ids(project, strict=True))
    except ValueError:
        current = None
    if wanted == current:
        return
    if wanted:
        project.writeEntry(SCOPE, KEY, json.dumps(wanted))
    else:
        project.removeEntry(SCOPE, KEY)


def _candidates(project, reference: str) -> List:
    """What a reference may designate: the layer of an id, or every layer of a name."""
    layer = project.mapLayer(reference)
    return [layer] if layer is not None else project.mapLayersByName(reference)


# The parts of the address of a layer that say which data it reads: its file, its table or its service first.
_DATA_NAMES = ("path", "table", "url")
_DATA_PARTS = ("layerName", "schema", "dbname", "service", "host", "port", "typename")


def _data_of(layer) -> Dict[str, str]:
    """Which data a vector layer reads, by the parts of its address; {} for a raster, and for a memory layer, that no
    other reads."""
    if not hasattr(layer, "vectorJoins") or layer.providerType() == "memory":
        return {}
    parts = QgsProviderRegistry.instance().decodeUri(layer.providerType(), layer.source()) or {}
    data = {part: str(parts[part]) for part in _DATA_NAMES + _DATA_PARTS if parts.get(part)}
    return data if any(name in data for name in _DATA_NAMES) else {"url": layer.source()}


def _same_data(first: Dict[str, str], second: Dict[str, str]) -> bool:
    """Whether two addresses are of the same data. A part only one of them says (the table of a GeoPackage of a single
    table, the server behind a service of PostgreSQL) is taken for the same: refused by mistake is the safer side."""
    name = next((name for name in _DATA_NAMES if name in first and name in second), None)
    if name is None or any(first[part].casefold() != second[part].casefold()
                           for part in first.keys() & second.keys() if part != "path"):
        return False
    return name != "path" or same_file(first[name], second[name])


class ProjectProtection:
    """The protected layers of the open project, read at each call: the user may change them at any time.

    An entry that cannot be read raises: the policy refuses the change (PROTECTION_UNREADABLE).
    """

    def name_of(self, reference: str) -> Optional[str]:
        project = QgsProject.instance()
        ids = set(read_ids(project, strict=True))
        if not ids:
            return None
        for candidate in _candidates(project, reference):
            if candidate.id() in ids:
                return candidate.name()
        return None

    def ids(self) -> List[str]:
        """The ids of the protected layers (an entry that cannot be read raises)."""
        return read_ids(strict=True)

    def names(self) -> List[str]:
        project = QgsProject.instance()
        return [layer.name() for layer in (project.mapLayer(layer_id) for layer_id in read_ids(project, strict=True))
                if layer is not None]

    def favorite_layers(self, favorite_id: str) -> List[str]:
        """The ids of the layers the favorite would change, found as applying it finds them.

        Raises whatever stops the favorites from being read: the policy then refuses the favorite, never runs it
        unchecked.
        """
        if not read_ids(strict=True):
            return []  # nothing protected: the favorite is not even read
        from ..public_api.operations import favorite_layers
        return [layer.id() for layer in favorite_layers(favorite_id)]

    def theme_layers(self, name: str) -> List[str]:
        """The ids of the layers applying the map theme ``name`` would restyle (current style, legend items)."""
        if not read_ids(strict=True):
            return []  # nothing protected: the theme is not even read
        from ..public_api.layer_tree import theme_changed_layers
        return theme_changed_layers(name)

    def panel_layers(self, name: str, arguments: Dict[str, Any]) -> List[str]:
        """The ids of the layers the custom panels would filter, or stop filtering, once the call ``name`` is done."""
        if not read_ids(strict=True):
            return []  # nothing protected: the panels are not even read
        from ...core.modules.call_layers import filtered
        from ..modules import store
        return filtered(store.read_modules(), store.direct(), name, arguments)

    def same_data(self, references: Sequence[str]) -> List[str]:
        """The ids of the protected layers that read the same data as one of ``references``: the same file or table
        opened twice, whose features are edited through either."""
        project = QgsProject.instance()
        protected = [layer for layer in map(project.mapLayer, read_ids(project, strict=True)) if layer is not None]
        if not protected:
            return []
        edited = [_data_of(layer) for reference in references for layer in _candidates(project, reference)]
        return [layer.id() for layer in protected
                if any(data and _same_data(data, _data_of(layer)) for data in edited)]

    def layers_joining(self, references: Sequence[str]) -> List[str]:
        """The ids of the vector layers that join one of ``references``: removing it takes it out of their joins."""
        project = QgsProject.instance()
        if not read_ids(project, strict=True):
            return []
        targets = {layer.id() for reference in references for layer in _candidates(project, reference)}
        return [layer.id() for layer in project.mapLayers().values() if hasattr(layer, "vectorJoins")
                and any(join.joinLayerId() in targets for join in layer.vectorJoins())]
