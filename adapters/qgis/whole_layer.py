# -*- coding: utf-8 -*-
"""A layer read without its filter, as it is shown: its fields, its joins and its aliases, what its filter hides too.

``adapters/backends/source_refusal.unfiltered_copy`` opens the bare source for the engines; a list of features shows
virtual fields, joins and value maps too, and asks for the same ids as the layer of the project.
"""
from __future__ import annotations

import logging
from typing import Any, Iterable

logger = logging.getLogger("FilterMate")

# The features of a clone keep their ids. PostgreSQL numbers a bigint, a text, a uuid or several fields as it meets them,
# and a clone shares that numbering with its layer (measured on 17/12/2026, 3.28 to 4.4); another provider may not.
STEADY = ("ogr", "spatialite", "memory", "postgres")


def keeps_ids(layer: Any) -> bool:
    """Whether a feature has the same id in a clone of ``layer``."""
    return layer.providerType() in STEADY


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
