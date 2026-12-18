# -*- coding: utf-8 -*-
"""The links between the layers of the project that the panels follow: the relations the project declares, and the
foreign keys their database declares.

A link only guessed from the names of two fields is never followed by itself: it is proposed (``core/modules/profile``).
"""
from __future__ import annotations

import logging
from typing import Dict, FrozenSet, Iterable, List, Tuple

from qgis.core import QgsProject, QgsRelationManager, QgsVectorLayer

from ...core.modules.facets import Link

logger = logging.getLogger("FilterMate.Modules")

# {the ids of the layers asked: the links their databases declare}: the catalogue of a server is asked once. Not their
# sources: that of PostgreSQL holds the filter, which changes at each click.
_FOUND: Dict[FrozenSet[str], Tuple[Link, ...]] = {}
MOST_SETS = 30


def _link(relation) -> List[Link]:
    """The link of a relation of one pair of fields. A key of several fields is followed by none of them alone; a
    relation made for a polymorphic one only holds for some of its features, and a date is not written as a key."""
    if not relation.isValid() or getattr(relation, "polymorphicRelationId", str)():
        return []
    pairs = relation.fieldPairs()
    if len(pairs) != 1:
        return []
    (child, parent), = pairs.items()
    for layer, name in ((relation.referencedLayer(), parent), (relation.referencingLayer(), child)):
        index = layer.fields().lookupField(name)
        if index < 0 or layer.fields().at(index).isDateOrTime():
            return []
    return [Link(relation.referencedLayerId(), parent, relation.referencingLayerId(), child)]


def declared(project=None) -> List[Link]:
    """The relations of the project (its properties, « Relations »)."""
    project = QgsProject.instance() if project is None else project
    return [link for _name, relation in sorted(project.relationManager().relations().items())
            for link in _link(relation)]


def _of_database(layers: List[QgsVectorLayer]) -> Tuple[Link, ...]:
    """The foreign keys between ``layers`` (PostgreSQL, GeoPackage)."""
    key = frozenset(layer.id() for layer in layers)
    if key not in _FOUND:
        try:
            found = [link for relation in QgsRelationManager.discoverRelations([], layers) for link in _link(relation)]
        except (AttributeError, RuntimeError, TypeError):
            logger.debug("The links of the database were not read", exc_info=True)
            found = []
        while len(_FOUND) >= MOST_SETS:
            _FOUND.pop(next(iter(_FOUND)))
        _FOUND[key] = tuple(found)
    return _FOUND[key]


def forget() -> None:
    """Another project is open: its layers may bear the ids of those of the last one."""
    _FOUND.clear()


def between(layers: Iterable[QgsVectorLayer], project=None) -> List[Link]:
    """The links between ``layers``, each once, those of the project first."""
    layers = list(layers)
    names = {layer.id() for layer in layers}
    if len(names) < 2:
        return []
    found = declared(project) + list(_of_database(layers))
    return [link for link in dict.fromkeys(found) if link.parent in names and link.child in names]
