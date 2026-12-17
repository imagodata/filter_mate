# -*- coding: utf-8 -*-
"""A layer read without its filter, as it is shown: its fields, its joins and its aliases, what its filter hides too.

``adapters/backends/source_refusal.unfiltered_copy`` opens the bare source for the engines; a list of features shows
virtual fields, joins and value maps too, and asks for the same ids as the layer of the project.
"""
from __future__ import annotations

import logging
from typing import Any, Iterable

logger = logging.getLogger("FilterMate")

# Their features keep their ids in a copy of the layer; elsewhere an id may be given as the features are met.
STEADY = ("ogr", "spatialite", "memory")
STEADY_KEYS = ("int2", "int4", "serial", "smallint", "integer")


def keeps_ids(layer: Any) -> bool:
    """Whether a feature has the same id in a copy of ``layer``."""
    provider = layer.providerType()
    if provider in STEADY:
        return True
    if provider != "postgres":
        return False
    keys = layer.primaryKeyAttributes()
    return len(keys) == 1 and layer.fields().at(keys[0]).typeName().lower() in STEADY_KEYS


def whole_copy(layer: Any) -> Any:
    """A copy of ``layer`` out of the project, without its filter; None when it cannot be made, or when its features
    would not be known by the same ids. The layer of the project is never touched."""
    try:
        if not keeps_ids(layer):
            return None
        copy = layer.clone()
        if copy is None or not copy.isValid():
            return None
        if copy.subsetString():
            copy.setSubsetString("")
        return None if copy.subsetString() else copy
    except (RuntimeError, AttributeError, TypeError) as error:
        logger.debug("%s", error)
        return None


def among(ids: Iterable[int]) -> Any:
    """The request of the features of ``ids`` a layer shows. Not ``setFilterFids`` nor ``getFeature``: OGR answers an
    id with its feature even when the filter of the layer hides it."""
    from qgis.core import QgsFeatureRequest
    request = QgsFeatureRequest().setFilterExpression(f"$id IN ({', '.join(str(int(fid)) for fid in ids) or 'NULL'})")
    request.setFlags(QgsFeatureRequest.Flag.NoGeometry)
    return request.setNoAttributes()


def shows(layer: Any, fid: int) -> bool:
    """Whether the filter of ``layer``, if any, lets the feature through."""
    return any(True for _feature in layer.getFeatures(among([fid]).setLimit(1)))
