# -*- coding: utf-8 -*-
"""How the thread and the cards of the agent name a layer: by its name, never by the id the model passed (2026-12-25).

A model often names a layer by its id (``Relief__MNS_Copernicus__ada11928_5545_...``): the question « Yes / No » and the
steps of the thread showed that id. Two layers of one name are told apart by their group in the layer tree, else by the
end of their id: never by a file, a table or a provider, as these words go back to the model in the recap of a
conversation, which names no source.

``pinned`` goes further: a call the user is asked about means one layer from the question to the tool, even when several
have its name, or another takes it meanwhile.

Read only, on the main thread. Nothing here raises: a layer that cannot be read keeps the words of the call.
"""
from __future__ import annotations

import logging
from typing import Any, Collection, Dict, Iterator, Sequence, Tuple

from qgis.core import QgsProject

from ...core.agent.recipes import LAYER_KEYS, PROCESSING

logger = logging.getLogger("FilterMate.agent")

_ID_END = 6  # characters of the id that tell two layers of one name apart, more when they end alike
_NAME, _PLACE = 55, 40  # a question cuts a line at 100 characters: what tells two layers apart is at its end
# The arguments whose value is a layer (``area``: a layer, a box or a WKT). An expression, a title, a path are never read.
_KEYS = LAYER_KEYS | {"above", "area", "centroid_targets", "child_layer", "coverage_layer", "layers_to_export",
                      "layers_to_filter", "parent_layer", "targets"}
_CRS_OF_A_LAYER = ("set_project_crs", "crs")  # a code, or a layer whose CRS is taken
# The calls whose layers are fixed when they are asked about (``pinned``): their question is read, nothing shows on the map
# which layer it means. The other tools take the layer they find when they run, and are said with the name of the call.
_PINNED = frozenset({"delete_features", "export_layers", "local_copy", "remove_layers"})


def told_apart(layer) -> str:
    """The name of ``layer``, a layer of the project; with its group, or the end of its id, when another has that name."""
    name = layer.name()
    project = QgsProject.instance()
    same = project.mapLayersByName(name)
    if len(same) < 2:
        return name
    root = project.layerTreeRoot()

    def groups(other) -> Tuple[str, ...]:
        """The groups it is in, from the top; none for a layer at the top of the tree."""
        node, path = root.findLayer(other.id()), []
        parent = node.parent() if node is not None else None
        while parent is not None and parent.parent() is not None:  # the root has no parent
            path.insert(0, parent.name())
            parent = parent.parent()
        return tuple(path)

    mine, own = groups(layer), layer.id()
    others = [other.id() for other in same if other.id() != own]
    paths = [groups(other) for other in same if other.id() != own]
    name = name if len(name) <= _NAME else f"{name[:_NAME - 1]}…"
    for size in range(1, len(mine) + 1):  # its group, else as much of the way to it as tells it apart from every other
        place = " / ".join(mine[-size:])
        if len(place) <= _PLACE and all(path[-size:] != mine[-size:] for path in paths):
            return f"{name} ({place})"
    size = _ID_END
    while size < len(own) and any(other.endswith(own[-size:]) for other in others):
        size += 1
    return f"{name} ({own[-size:]})"


def shown(reference: Any) -> str:
    """The name of the layer whose id is ``reference``; any other text as it is."""
    text = str(reference or "")
    try:
        layer = QgsProject.instance().mapLayer(text) if text else None
        return (told_apart(layer) if layer is not None else "") or text
    except (AttributeError, RuntimeError, TypeError):  # deleted by QGIS meanwhile, or not in the tree
        logger.debug("Agent: layer not named", exc_info=True)
        return text


def _taken(name: str, vectors_first: bool, before: Collection[str], made: Sequence[str]) -> str:
    """The id of the layer a tool takes for ``name``: the last of ``made`` that has it, else one of ``before`` that still has
    it, else the first; ``name`` itself for an id, or a name no layer has."""
    project = QgsProject.instance()
    if project.mapLayer(name) is not None:
        return name
    same = list(project.mapLayersByName(name))  # "" too: a layer may have no name, and the tool takes it
    if not same:
        return name
    just_made = {layer.id(): layer for layer in same if layer.id() in made}
    same = ([just_made[layer_id] for layer_id in reversed(made) if layer_id in just_made]
            or [layer for layer in same if layer.id() in before] or same)
    if vectors_first:
        from qgis.core import QgsVectorLayer
        same = [layer for layer in same if isinstance(layer, QgsVectorLayer)] or same
    return same[0].id()


def _references(arguments: Any) -> Iterator[Any]:
    for value in (arguments.get("layer"), arguments.get("layers")) if isinstance(arguments, dict) else ():
        yield from value if isinstance(value, list) else (value,)


def pinned(arguments: Any, tool: str, before: Any = None, made: Sequence[str] = ()) -> Any:
    """The ``arguments`` of a call of ``tool`` with the layers it would remove, empty, write or copy by their id;
    ``arguments`` itself when nothing changes, or for another tool.

    The layer is the one the tool takes for a name: the first that has it (``operations.resolve_layer``), the first vector
    layer for an export of vector layers alone (``introspection.describe_layer``). A layer to remove is listed once.
    ``before``: what this gave for the same call earlier; its layers are kept while they have their name. ``made``: the ids of
    the layers the agent made for this request, in order: « buffer Parcels, export the result », under the same name, is
    about the new layer. Not for a removal, which makes room for the new one."""
    if tool not in _PINNED or not isinstance(arguments, dict):
        return arguments
    vectors_first = tool == "export_layers" and arguments.get("raster_format") == "none"
    held = frozenset(item for item in _references(before) if isinstance(item, str))

    def fixed(value: Any) -> Any:
        if isinstance(value, str):
            return _taken(value, vectors_first, held, () if tool == "remove_layers" else made)
        if not isinstance(value, list):
            return value
        items = [fixed(item) if isinstance(item, str) else item for item in value]
        once = tool == "remove_layers" and all(isinstance(item, str) for item in items)
        return list(dict.fromkeys(items)) if once else items

    try:
        changed = {key: fixed(arguments[key]) for key in ("layer", "layers") if key in arguments}
    except (AttributeError, ImportError, RuntimeError, TypeError):
        logger.debug("Agent: layers not fixed", exc_info=True)
        return arguments
    return {**arguments, **changed} if any(arguments[key] != value for key, value in changed.items()) else arguments


def named(arguments: Any, tool: str = "") -> Dict[str, Any]:
    """The ``arguments`` of a call of ``tool`` with every layer in them named as the user knows it.

    Only where a layer is expected: under the keys that name one, at any depth, and in the values of an algorithm of
    Processing, whose parameters have the names of the algorithm. For what is written to the user only: the tool runs with
    the arguments of the call. A name stays as it is, even when several layers have it: a call asked about has their ids by
    then (``pinned``)."""

    def read(value: Any, here: bool, all_of_it: bool) -> Any:
        """``here``: a layer is expected; ``all_of_it``: under every key too (the values of an algorithm)."""
        if isinstance(value, str):
            return shown(value) if here and value else value
        if isinstance(value, dict):
            return {key: read(item, all_of_it or key in _KEYS, all_of_it) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [read(item, here, all_of_it) for item in value]
        return value

    if not isinstance(arguments, dict):
        return {}
    return {key: read(item, (tool, key) in (PROCESSING, _CRS_OF_A_LAYER) or key in _KEYS, (tool, key) == PROCESSING)
            for key, item in arguments.items()}
