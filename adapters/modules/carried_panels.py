# -*- coding: utf-8 -*-
"""The panels a GeoPackage export takes along, read in the project (core/modules/carried.py). On the main thread."""
from __future__ import annotations

import logging
from typing import Any, Collection, Dict, Optional, Sequence, Tuple

from qgis.core import QgsProject, QgsVectorLayer

from ...core.modules import carried, panel_layout
from ...core.modules.facets import Link
from . import layout_store, links, pages_store, store, twins_store

logger = logging.getLogger("FilterMate.Modules")


def _stands_for(project: Any, exported: Collection[str]) -> carried.StandsFor:
    """The layer of ``project`` a widget reads now, by its id, else by its name, when it is one of ``exported``."""
    def found(reference: carried.Reference) -> Optional[carried.Place]:
        layer = store.layer_of(dict(reference), project)
        return (layer.id(), layer.name()) if layer is not None and layer.id() in exported else None
    return found


def count(layer_ids: Collection[str], project: Any = None) -> int:
    """How many panels read one of these layers: those ``read`` takes."""
    project = QgsProject.instance() if project is None else project
    return len(carried.carried(store.read_modules(project), _stands_for(project, frozenset(layer_ids))))


def _links(project: Any, modules: Sequence[Dict[str, Any]]) -> Tuple[Link, ...]:
    """The links these panels count by. Those a database declares are said as the others: its keys are not in the
    file."""
    layers = [layer for layer in map(project.mapLayer, sorted(carried.layers_of(modules)))
              if isinstance(layer, QgsVectorLayer)]
    try:
        return tuple(links.between(layers, project))
    except Exception as exc:  # a database that does not answer: the panels go without its links
        logger.warning(f"The links between the layers exported were not read: {exc}")
        return ()


def read(layer_ids: Collection[str], project: Any = None) -> Optional[carried.Carried]:
    """The panels of ``project`` that read the layers exported; None when there is none."""
    project = QgsProject.instance() if project is None else project
    here = store.read_modules(project)
    modules = carried.carried(here, _stands_for(project, frozenset(layer_ids)))
    if not modules:
        return None
    layout, version = layout_store.read(project)
    return carried.Carried(
        modules=modules, known=carried.names_of(here), layout=layout if version == panel_layout.VERSION else None,
        pages=pages_store.read_pages(project), apart=twins_store.read_apart(project),
        direct=store.direct(project, here), links=_links(project, modules))
