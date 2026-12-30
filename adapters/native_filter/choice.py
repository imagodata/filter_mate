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
from itertools import islice
from types import SimpleNamespace
from typing import Any, Callable, Iterable, Iterator, List, Mapping, Optional, Sequence, Tuple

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

# 2026-12-27: past so many keys, those of a layer QGIS compares with an IN list one by one are looked up instead
# (``compares_each``). Of 100 000 features in memory, 1 000 keys took 2.2 s and 5 000 took 12 s; of a Shapefile, whose
# IN list OGR no longer reads past some 4 900 keys, 5 000 took 14 s. Looked up: 0.1 s, whatever their number.
MOST_COMPARED = 100
FIRST_KEYS = 1_000  # of more keys, those looked up first, enough most often: 0.2 s for 75 000 of them (2026-12-28)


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


def compares_each(layer) -> bool:
    """Whether QGIS compares each feature of ``layer`` with the keys of an IN list one after the other: in memory, and in
    the files that are no GeoPackage. A GeoPackage or a database looks them up."""
    try:
        from ..backends.ogr.expression_builder import OGRExpressionBuilder
    except (ImportError, ValueError):  # loaded outside the plugin package (unit tests)
        from adapters.backends.ogr.expression_builder import OGRExpressionBuilder
    return OGRExpressionBuilder._rescans_key_lists(layer)


def _number(key: Any) -> Any:
    """A key of a field of numbers, kept as a text."""
    for kind in (int, float):
        try:
            return kind(key)
        except ValueError:
            continue
    return key


def features_of_keys(layer, pk_name: Optional[str], keys: Iterable, geometry: bool = True,
                     key_only: bool = False) -> Iterator:
    """The features ``layer`` shows whose key is among ``keys``, as the expression of ``key_expression`` keeps them: the
    key of each feature is read, and looked up. In that one pass: asked for by their ids in QGIS, 3 000 features of a
    KML, a GML or a DXF, that OGR reads from the start for each, took 12 s (GDAL 3.8, 2026-12-28).

    Args:
        geometry: With their geometry.
        key_only: With no other field than their key.
    """
    try:
        from ...filtermate_core.filter.pk_formatter import is_null_value
    except (ImportError, ValueError):  # loaded on its own, with the plugin root on the path (unit tests)
        from filtermate_core.filter.pk_formatter import is_null_value
    fields = layer.fields()
    index = -1 if pk_name is None else fields.indexOf(pk_name)
    numeric = pk_name is None or fields.at(index).isNumeric()
    wanted = {(_number(key) if isinstance(key, str) else key) if numeric else str(key)
              for key in keys if not is_null_value(key)}
    request = QgsFeatureRequest()
    if not geometry:
        request.setFlags(QgsFeatureRequest.Flag.NoGeometry)
    if key_only:
        request.setSubsetOfAttributes([] if pk_name is None else [index])
    for feature in layer.getFeatures(request):
        key = feature.id() if pk_name is None else feature.attribute(index)
        if not is_null_value(key) and (key if numeric else str(key)) in wanted:
            yield feature


def _matching(layer, expression: str, pk_name: Optional[str], keys: Sequence, bare: bool = False,
              at_most: Optional[int] = None) -> Iterable:
    """The features ``expression`` keeps, the first ``at_most``. ``keys``: those of ``pk_name`` it lists, if it does.
    ``bare``: neither their geometry nor their other fields are read."""
    if len(keys) > MOST_COMPARED and compares_each(layer):
        return islice(features_of_keys(layer, pk_name, keys, geometry=not bare, key_only=bare), at_most)
    return layer.getFeatures(_request(layer, expression, bare, at_most))


def _request(layer, expression: str, bare: bool, at_most: Optional[int]) -> QgsFeatureRequest:
    """What ``_matching`` asks of ``layer``."""
    request = _with_layer_context(QgsFeatureRequest().setFilterExpression(expression), layer)
    if bare:
        request.setFlags(QgsFeatureRequest.Flag.NoGeometry)
        request.setNoAttributes()
    if at_most is not None:
        request.setLimit(at_most)
    return request


def features_matching(layer, expression: str, pk_name: Optional[str] = None, keys: Sequence = ()) -> list:
    """The features of ``layer`` the expression keeps, evaluated with the variables of the layer. ``keys``: those of
    ``pk_name`` it lists (``key_expression``), which may be too many to compare one by one."""
    return list(_matching(layer, expression, pk_name, keys))


def keys_let_through(layer, infos: Mapping, keys: Sequence, at_most: int = 2) -> Tuple[Optional[str], int]:
    """The expression that selects the features of ``keys``, and how many of them ``layer`` has, ``at_most``: its filter
    may hide the others. Neither geometry nor field is read. Not for a web service."""
    name, keys = _key_name(layer, infos), list(keys)
    expression, enough = _first_let_through(layer, infos, name, keys, at_most)
    if expression is None:
        return None, 0
    return expression, at_most if enough else sum(
        1 for _feature in _matching(layer, expression, name, keys, bare=True, at_most=at_most))


def features_let_through(layer, infos: Mapping, keys: Sequence, at_most: int) -> Tuple[Optional[str], Optional[List]]:
    """``keys_let_through``, with the features themselves, as ``features_matching`` reads them; None when there are more
    than ``at_most``. A file QGIS goes through is read once: counted, then read, a GeoJSON took 1 s more (2026-12-30).
    Elsewhere they are counted without their geometry nor their fields, then the few that are found asked for by their ids."""
    name, keys = _key_name(layer, infos), list(keys)
    expression, enough = _first_let_through(layer, infos, name, keys, at_most + 1)
    if expression is None or enough:
        return expression, None if enough else []
    once = compares_each(layer) and layer.providerType() != "memory"
    found = list(_matching(layer, expression, name, keys, bare=not once, at_most=at_most + 1))
    if len(found) > at_most:
        return expression, None
    if found and not once:
        ids = [feature.id() for feature in found]
        found = sorted(layer.getFeatures(QgsFeatureRequest().setFilterFids(ids)), key=lambda feature: feature.id())
    return expression, found


def _first_let_through(layer, infos: Mapping, name: Optional[str], keys: Sequence, at_most: int) -> Tuple[Optional[str], bool]:
    """The expression that selects the features of ``keys``, and whether the first ones tell already that ``layer`` has
    ``at_most`` of them."""
    def listing(some: Sequence) -> Optional[str]:
        return key_expression(name, some, infos.get("primary_key_is_numeric", True), in_list_max=_in_list_max(layer))
    expression, first = listing(keys), keys[:FIRST_KEYS + at_most]
    if expression is None or len(first) == len(keys) or compares_each(layer):
        return expression, False
    looked_up = listing(first)  # None: they have no value
    # Gone through by QGIS alone: each feature Python is given lets the tasks go first, 0.15 s for 2,000 of them while one
    # reads a long layer for a panel (2026-12-28)
    return expression, looked_up is not None and layer.materialize(
        _request(layer, looked_up, True, at_most)).featureCount() == at_most


def let_through_apart(layer, infos: Mapping, keys: Sequence, at_most: int = 2) -> Tuple[Optional[str], Callable]:
    """``keys_let_through``, for a task: the expression, and what counts the features it keeps once it is given
    ``features(request)``. ``layer`` is asked for nothing then."""
    name, keys, fields = _key_name(layer, infos), list(keys), layer.fields()
    expression = key_expression(name, keys, infos.get("primary_key_is_numeric", True), in_list_max=_in_list_max(layer))
    looked_up = len(keys) > MOST_COMPARED and compares_each(layer)  # as ``_matching``
    request = None if looked_up or expression is None else _request(layer, expression, True, at_most)

    def count(features: Callable[[Any], Iterable]) -> int:
        if expression is None:
            return 0
        found = features(request) if request is not None else islice(features_of_keys(
            SimpleNamespace(fields=lambda: fields, getFeatures=features), name, keys, geometry=False, key_only=True), at_most)
        return sum(1 for _feature in found)
    return expression, count


def read_for_key(layer, infos: Mapping, ids: Sequence) -> List:
    """The features ``ids`` (their ids in QGIS), with their key alone: neither geometry nor another field is read."""
    name = _key_name(layer, infos)
    request = QgsFeatureRequest().setFilterFids(ids)
    request.setFlags(QgsFeatureRequest.Flag.NoGeometry)
    request.setSubsetOfAttributes([layer.fields().indexOf(name)] if name else [])
    return list(layer.getFeatures(request))


def ids_shown(layer, infos: Mapping, keys: Sequence) -> List:
    """The ids in QGIS of the features of ``keys`` that ``layer`` shows: not those its filter hides."""
    name, keys = _key_name(layer, infos), list(keys)
    expression = key_expression(name, keys, infos.get("primary_key_is_numeric", True), in_list_max=_in_list_max(layer))
    if expression is None:
        return []
    return [feature.id() for feature in _matching(layer, expression, name, keys, bare=True)]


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
    name = None
    if mode == CUSTOM:
        keys, expression = (), (expression or "").strip()
        if is_display_expression(expression):
            return ChoiceReading(expression=expression, empty=True)
        selection = expression
    else:
        keys = list(keys or ())[:1] if mode == SINGLE else list(keys or ())
        if not keys:
            return ChoiceReading(empty=True)
        name = _key_name(layer, infos)
        selection = key_expression(name, keys, infos.get("primary_key_is_numeric", True), single=mode == SINGLE,
                                   in_list_max=_in_list_max(layer))
    features = features_matching(layer, selection, name, keys)
    if not features:
        return ChoiceReading(expression=selection, refusal=REFUSED_KEEPS_NOTHING)
    return ChoiceReading(features=features, expression=selection)
