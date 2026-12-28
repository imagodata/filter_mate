# -*- coding: utf-8 -*-
"""The conditions of a panel that the filter of a layer cannot hold as they are: the expression of a list on
« Expression », and any condition on a joined or a virtual field.

What the user types is a QGIS expression, as in EXPLORING: the filter of a layer is written in the language of its
provider. It is translated when every part of it can be (``native_filter_translation.subset_for_layer``, with the
features QGIS keeps for the parts that cannot, on SQLite and PostgreSQL); else QGIS reads the features it keeps, with
the variables of the layer, and the filter keeps their keys. A memory layer reads a QGIS expression as it is.

A joined or a virtual field is no column of the source (2026-12-28: SQLite took ``"owners_owner"`` for a text and
the layer was left empty): QGIS reads the features the condition keeps and the filter lists them, as Filter of
FILTERING does (``listed_condition``).
"""
from typing import Any, Mapping, Optional

from qgis.core import QgsExpression

from ..native_filter.choice import _in_list_max, _key_name, features_matching, key_expression
from ..qgis.native_filter_translation import subset_for_layer
from ..qgis.source_capability_probe import reads_beyond_source

try:
    from ...filtermate_core.filter.native_dialect import HYBRID_MAX_KEYS
except ImportError:  # plugin root on sys.path in pure unit tests
    from filtermate_core.filter.native_dialect import HYBRID_MAX_KEYS

KEEPS_NOTHING = "keeps_nothing"
NO_KEY = "no_key"
TOO_MANY = "too_many"
REFUSED = "refused"


class Unwritten(ValueError):
    """The condition cannot be written in the filter of the layer; ``args[0]`` says why (a code above), and for
    ``REFUSED`` ``args[1]`` is the message to tell."""


def _key(layer: Any, infos: Mapping, row: Mapping) -> Optional[str]:
    """The key of the features of the layer: that FilterMate read, else the one of a list of features."""
    key = _key_name(layer, infos)
    if key is None and row.get("key") and row.get("key") != row.get("field"):
        key = row["key"] if layer.fields().indexOf(row["key"]) >= 0 else None
    return key


def _numeric(layer: Any, key: str, infos: Mapping) -> bool:
    if infos.get("primary_key_name") == key and "primary_key_is_numeric" in infos:
        return bool(infos["primary_key_is_numeric"])
    index = layer.fields().indexOf(key)
    return index >= 0 and layer.fields().at(index).isNumeric()


def native_condition(layer: Any, row: Mapping, infos: Mapping) -> str:
    """The condition the subset of ``layer`` holds for the expression of ``row``.

    Args:
        layer: The layer of the list, filtered by the rows of the pass before it.
        row: A list on « Expression » that filters (``choosers.filters_by_expression``).
        infos: Its ``infos`` in PROJECT_LAYERS (``primary_key_name``, ``primary_key_is_numeric``); {} when not read.

    Raises:
        Unwritten: It keeps no feature, the layer has no key to list them by, or they are too many to list.
    """
    expression = str(row.get("expression") or "").strip()
    if layer.providerType() == "memory":
        return f"({expression})"
    key = _key(layer, infos, row)
    native = subset_for_layer(layer, expression, key_name=key, evaluate=key is not None)
    if isinstance(native, str) and native:
        return f"({native})"
    if key is None:
        raise Unwritten(NO_KEY)
    keys = [feature[key] for feature in features_matching(layer, expression)]
    if not keys:
        raise Unwritten(KEEPS_NOTHING)
    if len(keys) > HYBRID_MAX_KEYS:
        raise Unwritten(TOO_MANY)
    return key_expression(key, keys, _numeric(layer, key, infos), in_list_max=_in_list_max(layer))


def beyond_source(layer: Any, condition: str) -> bool:
    """Whether ``condition`` names a joined or a virtual field of ``layer``; False for a raster or a point cloud."""
    if not callable(getattr(layer, "fields", None)):
        return False
    return reads_beyond_source(layer, QgsExpression(condition).referencedColumns())


def listed_condition(layer: Any, condition: str, row: Mapping, infos: Mapping) -> str:
    """The list of the features of ``layer`` that QGIS keeps with ``condition``, for its filter.

    Args:
        layer: The layer, filtered by the rows of the pass before this one.
        condition: A QGIS expression (its literals quoted as QGIS reads them).
        row: The row that asks it (``key``, ``field``); {} for a condition asked of a linked layer.
        infos: Its ``infos`` in PROJECT_LAYERS (``primary_key_name``, ``primary_key_is_numeric``).

    Raises:
        Unwritten: It keeps no feature, the features are too many to list, or this source cannot list them.
    """
    from ...core.tasks.executors.attribute_filter_executor import AttributeFilterExecutor
    features = features_matching(layer, condition)
    if not features:
        raise Unwritten(KEEPS_NOTHING)
    if len(features) > HYBRID_MAX_KEYS:
        raise Unwritten(TOO_MANY)
    key = _key(layer, infos, row)
    provider = {"postgres": "postgresql", "spatialite": "spatialite"}.get(layer.providerType(), "ogr")
    executor = AttributeFilterExecutor(layer, provider, key, table_name=infos.get("layer_table_name"),
                                       combine_operator=None)
    listed = executor.build_feature_id_expression(features, is_numeric=key is None or _numeric(layer, key, infos))
    refusal = executor.last_refusal or (listed and executor._compared_list_refusal(listed))
    if refusal or not listed:
        raise Unwritten(REFUSED, refusal or "")
    return f"({listed})"
