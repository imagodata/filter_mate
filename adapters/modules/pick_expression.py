# -*- coding: utf-8 -*-
"""The expression of a list on « Expression », in the language of the source of its layer.

What the user types is a QGIS expression, as in EXPLORING: the filter of a layer is written in the language of its
provider. It is translated when every part of it can be (``native_filter_translation.subset_for_layer``, with the
features QGIS keeps for the parts that cannot, on SQLite and PostgreSQL); else QGIS reads the features it keeps, with
the variables of the layer, and the filter keeps their keys. A memory layer reads a QGIS expression as it is.
"""
from typing import Any, Mapping, Optional

from ..native_filter.choice import _in_list_max, _key_name, features_matching, key_expression
from ..qgis.native_filter_translation import subset_for_layer

try:
    from ...filtermate_core.filter.native_dialect import HYBRID_MAX_KEYS
except ImportError:  # plugin root on sys.path in pure unit tests
    from filtermate_core.filter.native_dialect import HYBRID_MAX_KEYS

KEEPS_NOTHING = "keeps_nothing"
NO_KEY = "no_key"
TOO_MANY = "too_many"


class Unwritten(ValueError):
    """The expression cannot be written in the filter of the layer; ``args[0]`` says why (a code above)."""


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
