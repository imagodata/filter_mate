# -*- coding: utf-8 -*-
"""A clone of a layer that can be drawn, a temporary layer with a spatial index included.

``index=yes`` in the source of a temporary (memory) layer makes QGIS build an index with the copy, before the features
are handed over to it. Up to QGIS 3.44 nothing fills it then: ``QgsVectorLayer.clone()`` counts its features and finds
none in a rectangle, so it draws nothing. Checked on 3.28, 3.34 and 3.44 (4.4 fills the index).
"""
from __future__ import annotations

import logging
import re
from typing import Any, Optional

logger = logging.getLogger("FilterMate.clone")


def without_index(source: str) -> str:
    """The source of a temporary layer without ``index=yes``."""
    return re.sub(r"(?<=[?&])index=yes(?:&|$)", "", source or "")


def _finds_its_features(layer: Any) -> bool:
    """Whether a request by rectangle finds the first feature ``layer`` shows; False when it shows none."""
    from qgis.core import QgsFeatureRequest
    for feature in layer.getFeatures(QgsFeatureRequest().setNoAttributes()):
        if not feature.hasGeometry() or feature.geometry().isEmpty():
            continue
        box = feature.geometry().boundingBox()
        box.grow(1e-6)
        return any(True for _ in layer.getFeatures(QgsFeatureRequest().setNoAttributes().setFilterRect(box).setLimit(1)))
    return False


def clone_layer(layer: Any) -> Optional[Any]:
    """``layer.clone()``, its features found by rectangle; None when QGIS makes no clone.

    Raises:
        RuntimeError: The layer was deleted meanwhile.
    """
    clone = layer.clone()
    if clone is None or (layer.providerType() or "").lower() != "memory":
        return clone
    source = clone.source()
    bare = without_index(source)
    if bare == source or _finds_its_features(clone):
        return clone
    subset = clone.subsetString()
    clone.setDataSource(bare, clone.name(), "memory")  # the style, the aliases and the virtual fields stay
    clone.dataProvider().handlePostCloneOperations(layer.dataProvider())  # shared with the layer until one changes
    if subset:
        clone.setSubsetString(subset)
    clone.updateExtents()
    return clone
