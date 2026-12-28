# -*- coding: utf-8 -*-
"""The one reading of a choice of source features: a mode, an expression and keys -> features and the expression
that selects them.

EXPLORING reads its widgets through these functions (ExploringController.get_exploring_features); a panel reads
the choice it keeps (``read_choice``). The expressions are those EXPLORING has always built: they are stored in the
history and the favorites. The remote reading of a web service choice (ExploringController._remote_features) is
not here: ``read_choice`` refuses a web service source.
"""
import logging
from dataclasses import dataclass, field
from typing import Any, List, Mapping, Optional, Sequence, Tuple

from qgis.core import QgsFeatureRequest

try:
    from ...core.modules.spatial import is_display_expression  # the rule is pure: a panel compiles its pass with it
except ImportError:  # loaded outside the plugin package (unit tests)
    from core.modules.spatial import is_display_expression

logger = logging.getLogger("FilterMate.NativeFilter")

SINGLE, MULTIPLE, CUSTOM = "single_selection", "multiple_selection", "custom_selection"
MODES = (SINGLE, MULTIPLE, CUSTOM)

# Why a choice cannot filter (ChoiceReading.refusal): codes, worded by the panel that shows them.
REFUSED_WEB_SERVICE = "web_service"  # a web service layer is not the source of a panel filter (Simon, 2026-12-07)
REFUSED_KEEPS_NOTHING = "keeps_nothing"  # the choice keeps no feature of its layer


def _key_formatter():
    """(QGIS_EXPRESSION, format_key_literal, quote_identifier): what writes a key and its field."""
    try:
        from ...filtermate_core.domain.cross_filter import quote_identifier
        from ...filtermate_core.filter.pk_formatter import QGIS_EXPRESSION, format_key_literal
    except (ImportError, ValueError):  # loaded on its own, with the plugin root on the path (unit tests)
        from filtermate_core.domain.cross_filter import quote_identifier
        from filtermate_core.filter.pk_formatter import QGIS_EXPRESSION, format_key_literal
    return QGIS_EXPRESSION, format_key_literal, quote_identifier


def _with_layer_context(request, layer):
    """The request with the global, project and layer variables of ``layer``, as the filter task evaluates."""
    try:
        try:
            from ..backends.source_refusal import with_layer_context
        except (ImportError, ValueError):
            from adapters.backends.source_refusal import with_layer_context
        with_layer_context(request, layer)
    except Exception:  # nosec B110 - no context: the request evaluates without variables, as before
        pass
    return request


def _capability(layer):
    try:
        from ...filtermate_core.domain.source_capability import classify_layer
    except (ImportError, ValueError):
        from filtermate_core.domain.source_capability import classify_layer
    return classify_layer(layer)


def _is_web_service(layer) -> bool:
    return _capability(layer).is_remote_service


def _in_list_max(layer) -> Optional[int]:
    try:
        return _capability(layer).in_list_max
    except Exception:  # nosec B110 - an unknown source: one IN list
        return None


def key_expression(pk_name: Optional[str], keys: Sequence, pk_is_numeric: Any, *, single: bool = False,
                   in_list_max: Optional[int] = None) -> Optional[str]:
    """The expression that selects the features of ``keys``.

    Args:
        pk_name: The key field; None reads the QGIS feature ids (``$id``).
        keys: The key values (feature ids without a key field).
        pk_is_numeric: Numeric keys are written unquoted when they are numbers (format_key_literal).
        single: ``"key" = value`` (one feature) rather than an IN list.
        in_list_max: The most literals one IN list may hold (Oracle 1000): longer lists are OR-ed.

    Returns:
        The expression, None without a key.
    """
    keys = list(keys or ())
    if not keys:
        return None
    if pk_name is None:
        ids = [str(key) for key in keys]
        return f'$id = {ids[0]}' if single else f'$id IN ({", ".join(ids)})'
    dialect, format_key_literal, quote_identifier = _key_formatter()
    literals = [format_key_literal(key, bool(pk_is_numeric), dialect) for key in keys]
    field_ref = quote_identifier(pk_name)
    if single:
        return f'{field_ref} = {literals[0]}'
    chunk = in_list_max or len(literals)
    lists = [f'{field_ref} IN ({", ".join(literals[i:i + chunk])})' for i in range(0, len(literals), chunk)]
    return lists[0] if len(lists) == 1 else "(" + " OR ".join(lists) + ")"


def features_matching(layer, expression: str) -> list:
    """The features of ``layer`` the expression keeps, evaluated with the variables of the layer."""
    request = _with_layer_context(QgsFeatureRequest().setFilterExpression(expression), layer)
    return list(layer.getFeatures(request))


def keys_let_through(layer, infos: Mapping, keys: Sequence, at_most: int = 2) -> Tuple[Optional[str], int]:
    """The expression that selects the features of ``keys``, and how many of them ``layer`` has, ``at_most``: its filter
    may hide the others. Neither geometry nor field is read. Not for a web service."""
    expression = key_expression(_key_name(layer, infos), keys, infos.get("primary_key_is_numeric", True),
                                in_list_max=_in_list_max(layer))
    if expression is None:
        return None, 0
    request = _with_layer_context(QgsFeatureRequest().setFilterExpression(expression), layer)
    request.setFlags(QgsFeatureRequest.Flag.NoGeometry)
    request.setNoAttributes()
    request.setLimit(at_most)
    return expression, sum(1 for _feature in layer.getFeatures(request))


def read_for_key(layer, infos: Mapping, ids: Sequence) -> List:
    """The features ``ids`` (their ids in QGIS), with their key alone: neither geometry nor another field is read."""
    name = _key_name(layer, infos)
    request = QgsFeatureRequest().setFilterFids(ids)
    request.setFlags(QgsFeatureRequest.Flag.NoGeometry)
    request.setSubsetOfAttributes([layer.fields().indexOf(name)] if name else [])
    return list(layer.getFeatures(request))


def ids_shown(layer, infos: Mapping, keys: Sequence) -> List:
    """The ids in QGIS of the features of ``keys`` that ``layer`` shows: not those its filter hides."""
    expression = key_expression(_key_name(layer, infos), keys, infos.get("primary_key_is_numeric", True),
                                in_list_max=_in_list_max(layer))
    if expression is None:
        return []
    request = _with_layer_context(QgsFeatureRequest().setFilterExpression(expression), layer)
    request.setFlags(QgsFeatureRequest.Flag.NoGeometry)
    request.setNoAttributes()
    return [feature.id() for feature in layer.getFeatures(request)]


@dataclass(frozen=True)
class ChoiceReading:
    """A choice read: its features and selection expression; ``empty`` (nothing chosen: the filter is skipped);
    ``refusal`` (why it cannot filter: REFUSED_WEB_SERVICE, REFUSED_KEEPS_NOTHING)."""

    features: List = field(default_factory=list)
    expression: str = ""
    empty: bool = False
    refusal: Optional[str] = None


def _key_name(layer, infos: Mapping) -> Optional[str]:
    """The key field of the source, None when it is no field of the layer (the feature id, core.domain.stable_key)."""
    pk_name = infos.get("primary_key_name")
    try:
        if pk_name and layer.fields().indexOf(pk_name) < 0:
            return None
    except (RuntimeError, AttributeError):
        pass
    return pk_name or None


def read_choice(layer, infos: Mapping, mode: str, expression: str = "", keys: Sequence = ()) -> ChoiceReading:
    """Read a choice kept by a panel: the features it selects in ``layer``.

    Args:
        layer: The source layer.
        infos: Its ``infos`` in PROJECT_LAYERS (``primary_key_name``, ``primary_key_is_numeric``).
        mode: ``single_selection``, ``multiple_selection`` or ``custom_selection`` (the groupboxes of EXPLORING).
        expression: The selection expression (``custom_selection``).
        keys: The key values chosen (``single_selection``: the first one).

    Returns:
        The reading. An empty expression, a field or no key is an empty choice; a choice that keeps no feature,
        or a web service source, is refused.

    Raises:
        ValueError: An unknown mode.
    """
    if mode not in MODES:
        raise ValueError(f"Unknown choice mode: {mode!r}")
    if _is_web_service(layer):
        return ChoiceReading(refusal=REFUSED_WEB_SERVICE)
    if mode == CUSTOM:
        expression = (expression or "").strip()
        if is_display_expression(expression):
            return ChoiceReading(expression=expression, empty=True)
        selection = expression
    else:
        keys = list(keys or ())[:1] if mode == SINGLE else list(keys or ())
        if not keys:
            return ChoiceReading(empty=True)
        selection = key_expression(_key_name(layer, infos), keys, infos.get("primary_key_is_numeric", True),
                                   single=mode == SINGLE, in_list_max=_in_list_max(layer))
    features = features_matching(layer, selection)
    if not features:
        return ChoiceReading(expression=selection, refusal=REFUSED_KEEPS_NOTHING)
    return ChoiceReading(features=features, expression=selection)
