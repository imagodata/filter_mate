# -*- coding: utf-8 -*-
"""How the thread and the cards of the agent name a layer: by its name, never by the id the model passed (2026-12-25).

A model often names a layer by its id (``Relief__MNS_Copernicus__ada11928_5545_...``): the question « Yes / No » and the
steps of the thread showed that id. Two layers of one name are told apart by their group in the layer tree, else by the
end of their id: never by a file, a table or a provider, as these words go back to the model in the recap of a
conversation, which names no source.

Read only, on the main thread. Nothing here raises: a layer that cannot be read keeps the words of the call.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Tuple

from qgis.core import QgsProject

from ...core.agent.recipes import LAYER_KEYS, PROCESSING

logger = logging.getLogger("FilterMate.agent")

_ID_END = 6  # characters of the id that tell two layers of one name apart, more when they end alike
# The arguments whose value is a layer (``area``: a layer, a box or a WKT). An expression, a title, a path are never read.
_KEYS = LAYER_KEYS | {"above", "area", "child_layer", "coverage_layer", "parent_layer"}
# The tools that take the first layer of a name (``operations.resolve_layer``) and cannot be tried for nothing: the question
# says which one it is when several have that name. The other tools have their own way to choose, and the name is left.
_FIRST_OF_ITS_NAME = frozenset({"delete_features", "export_layers", "remove_layers"})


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

    paths = {other.id(): groups(other) for other in same}
    mine = paths.get(layer.id(), ())
    for start in (-1, 0):  # its group, else the whole path to it
        if mine and [path[start:] for path in paths.values()].count(mine[start:]) == 1:
            return f"{name} ({' / '.join(mine[start:])})"
    own, others = layer.id(), [layer_id for layer_id in paths if layer_id != layer.id()]
    size = _ID_END
    while size < len(own) and any(other.endswith(own[-size:]) for other in others):
        size += 1
    return f"{name} ({own[-size:]})"


def _said(reference: Any, by_name: bool) -> str:
    text = str(reference or "")
    try:
        project = QgsProject.instance()
        layer = project.mapLayer(text) if text else None
        if layer is None and text and by_name:
            layer = next(iter(project.mapLayersByName(text)), None)
        return (told_apart(layer) if layer is not None else "") or text
    except (AttributeError, RuntimeError, TypeError):  # deleted by QGIS meanwhile, or not in the tree
        logger.debug("Agent: layer not named", exc_info=True)
        return text


def shown(reference: Any) -> str:
    """The name of the layer whose id is ``reference``; any other text as it is."""
    return _said(reference, False)


def taken(reference: Any) -> str:
    """The name of the layer a tool takes for ``reference``, an id or a name: the first of that name, told apart from the
    others."""
    return _said(reference, True)


def named(arguments: Any, tool: str = "") -> Dict[str, Any]:
    """The ``arguments`` of a call of ``tool`` with every layer in them named as the user knows it.

    Only where a layer is expected: under the keys that name one, at any depth, and in the values of an algorithm of
    Processing, whose parameters have the names of the algorithm. For what is written to the user only: the tool runs with
    the arguments of the model."""
    name = taken if tool in _FIRST_OF_ITS_NAME else shown

    def read(value: Any, here: bool, all_of_it: bool) -> Any:
        """``here``: a layer is expected; ``all_of_it``: under every key too (the values of an algorithm)."""
        if isinstance(value, str):
            return name(value) if here and value else value
        if isinstance(value, dict):
            return {key: read(item, all_of_it or key in _KEYS, all_of_it) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [read(item, here, all_of_it) for item in value]
        return value

    if not isinstance(arguments, dict):
        return {}
    return {key: read(item, (tool, key) == PROCESSING or key in _KEYS, (tool, key) == PROCESSING)
            for key, item in arguments.items()}
