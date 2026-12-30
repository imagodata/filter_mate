# -*- coding: utf-8 -*-
"""The widgets of the custom panels in QGIS: their figures and charts read from the layers, their filters read back.

The dashboard of the agent kept its widgets here too until 2026-12-13: a project of 5.1 opens them as a custom panel
(adapters/modules/dashboard.py)."""
from __future__ import annotations

import logging
import math
from typing import Any, Callable, Dict, List, Optional, Tuple

from qgis.core import QgsExpression, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QCoreApplication, QDate, QDateTime, QTime, Qt

from ...core.agent.widgets import (
    CATEGORIES, WidgetError, category_bars, conjuncts, histogram_bars, RangeReading, label_bars, read_range,
    rest_of_filter, widget_conditions,
)
from ...core.modules import map_zone
from ...core.modules.map_zone import MAP_ZONE
from ...core.modules.widget_types import (
    CLOUD_READ, DATE, MAX_WIDGET_EXPRESSION, NO_FEATURES, NUMBER, PER, RASTER_KINDS, SHARE, TEXT, _number,
)
from ..qgis.point_cloud_capability import is_point_cloud_layer, is_raster_layer

logger = logging.getLogger("FilterMate.agent")


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentWidgets", text)


def quote_field(name: str) -> str:
    return QgsExpression.quotedColumnRef(name)


def quote_value(value: Any) -> str:
    return QgsExpression.quotedValue(value)


def value_quoter(layer) -> Callable[[Any], str]:
    """Quote values for this layer's subset dialect; feature requests still use ``quote_value`` (QGIS).

    SQL string literals preserve backslashes and literal newlines/tabs. Memory and service subsets use QGIS
    expressions, which interpret backslashes as escapes. Use the same dialect policy as the filter backends.
    """
    try:
        from ...filtermate_core.domain.source_capability import classify_layer
        from ...filtermate_core.filter.pk_formatter import sql_string_literal
    except ImportError:  # loaded outside the plugin package (unit tests)
        from filtermate_core.domain.source_capability import classify_layer
        from filtermate_core.filter.pk_formatter import sql_string_literal
    if layer is None or classify_layer(layer).subset_is_qgis_expression:
        return quote_value

    def quoted(value: Any) -> str:
        if isinstance(value, str):
            return sql_string_literal(value)
        return str(int(value)) if isinstance(value, bool) and _ogr_sql(layer) else quote_value(value)
    return quoted


def _ogr_sql(layer) -> bool:
    """Whether the filter of ``layer`` is read by the SQL of OGR, which knows neither TRUE nor FALSE (a Shapefile, a
    GeoJSON): a GeoPackage and a database do."""
    try:
        return layer.providerType() == "ogr" and (layer.storageType() or "").upper() not in ("GPKG", "SQLITE")
    except (AttributeError, RuntimeError):
        return False


def widget_layer(widget: Dict[str, Any]):
    """The layer a widget reads: a vector layer, or a point cloud or a raster for those that take one
    (``CLOUD_READ``, ``RASTER_KINDS``: their callers ask what it is before they read a feature); None when it is
    gone."""
    layer = QgsProject.instance().mapLayer(widget.get("layer_id", ""))
    kind = widget.get("kind")
    if isinstance(layer, QgsVectorLayer):
        return layer if layer.isValid() and kind not in NO_FEATURES else None
    cloud = is_point_cloud_layer(layer)
    taken = kind in CLOUD_READ and cloud or kind in RASTER_KINDS and is_raster_layer(layer)
    if kind == MAP_ZONE and not map_zone.reads(widget, cloud):
        return None  # a zone drawn for a layer of another sort, found again by its name
    return layer if taken and layer.isValid() else None


def _plain(value: Any) -> Any:
    """A QGIS value as plain JSON; None for NULL."""
    if value is None:
        return None
    is_null = getattr(value, "isNull", None)
    if callable(is_null) and is_null():
        return None
    if isinstance(value, (bool, int, float, str)):
        return value
    to_string = getattr(value, "toString", None)
    if callable(to_string):
        # A date, a time: its ISO text, which a filter compares and a chart shows. str() gave the Python
        # spelling of the object ("PyQt5.QtCore.QDate(2020, 1, 1)"), and a widget of values filtered with it.
        try:
            return to_string(Qt.DateFormat.ISODate)
        except TypeError:  # not a date (QByteArray...)
            pass
    return str(value)


def summary_expressions(layer, data_expression="", label_expression=""):
    """Validate widget expressions against the source layer before saving their definition."""
    options = dict(data_expression=data_expression, label_expression=label_expression)
    if not any(options.values()):
        return options
    from qgis.core import QgsExpressionContext, QgsExpressionContextUtils
    context = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(layer))
    context.setFields(layer.fields())
    for key, text in options.items():
        if not text:
            continue
        if not isinstance(text, str) or len(text) > MAX_WIDGET_EXPRESSION:
            raise WidgetError(_tr("The widget expression is too long."))
        expression = QgsExpression(text)
        if expression.hasParserError() or not expression.prepare(context):
            raise WidgetError(expression.parserErrorString() or expression.evalErrorString()
                              or _tr("The widget expression is invalid."))
    return options


def summary_expressions_problem(layer, text: str) -> bool:
    """Whether ``text`` no longer reads on ``layer`` (a field it names renamed, removed)."""
    try:
        summary_expressions(layer, data_expression=text)
    except WidgetError:
        return True
    return False


# The last filter a widget wrote on a layer: {layer id: (what it asked, what the layer then held)}. A backend may hand
# back the text of a filter written another way (server dialect: brackets, numbers, N'..'): as long as the layer holds
# what it held then, the filter is read as it was asked, so that the conditions of the widgets are found in it.
_WRITTEN: Dict[str, Tuple[str, str]] = {}


def filter_of(layer) -> str:
    """The filter of a layer in the words the widgets wrote it with."""
    from ..modules import layer_filter
    held = layer_filter.read(layer)
    asked, answered = _WRITTEN.get(layer.id(), ("", None))
    return asked if held == answered and asked else held


def _cheap_count(layer) -> Optional[int]:
    """The features of ``layer`` as filtered now, an ``Estimate`` when PostgreSQL only estimates them or its filter is
    not exactly the one asked. featureCount() of a web service can ask its server, on the main thread, at each refresh:
    not read."""
    from ..modules.long_reads import file_count, filtered_file
    from ..qgis.feature_count import exact_feature_count, of_result
    from ..qgis.source_capability_probe import counts_cheaply
    file = filtered_file(layer)  # counted in a task already (``WidgetsDriver._count_first``)
    count = file_count(file, layer) if file is not None else None
    if count is None or count < 0:
        count = exact_feature_count(layer) if counts_cheaply(layer) else None
    return of_result(layer, count) if isinstance(count, int) and count >= 0 else None


def stat_value(widget: Dict[str, Any], selected_only: bool = False, *, extent=None, ahead=None) -> Optional[float]:
    """The number of a stat widget on its layer as filtered now; None when it cannot be computed. A count PostgreSQL
    only estimates, and a ratio of one, keep the mark ``estimated`` (feature_count.py): the panel says « ≈ ».
    ``ahead``: as for ``_field_values``."""
    layer = widget_layer(widget)
    if layer is None:
        return None
    if widget.get("aggregate") == PER:
        other = widget_layer(dict(widget["per"], kind=widget.get("kind")))
        if selected_only or extent is not None or other is None:
            return None
        count, others = _cheap_count(layer), _cheap_count(other)
        if count is None or not others:
            return None
        from ..qgis.feature_count import Estimate, EstimatedRatio
        estimated = isinstance(count, Estimate) or isinstance(others, Estimate)
        return EstimatedRatio(count / others) if estimated and count else count / others  # none kept: 0, exact
    if widget.get("aggregate") == SHARE:
        return _field_values(widget, selected_only, extent=extent, ahead=ahead, then=lambda values: float(
            sum(value in widget["among"] for value in values)))
    if widget.get("aggregate") == "count":
        if not selected_only and extent is None:
            return _cheap_count(layer)
        if ahead is not None:
            return _feature_count(layer, selected_only, extent, ahead)
    from ..public_api.introspection import layer_statistics
    key = {"min": "minimum", "max": "maximum"}.get(widget["aggregate"], widget["aggregate"])
    if widget["aggregate"] != "count" and (widget.get("data_expression") or ahead is not None):
        from ..public_api.introspection import _Series
        if not widget.get("data_expression"):
            index = layer.fields().lookupField(widget["field"])
            if index < 0 or not layer.fields().at(index).isNumeric():
                return None  # texts, dates: no figure, as ``layer_statistics`` says below

        def figure(values):
            series = _Series(numeric=True)
            for value in values:
                series.add(_number(value))
            return series.summary().get(key)
        return _field_values(widget, selected_only, extent=extent, ahead=ahead, then=figure)
    try:
        field = "" if widget.get("aggregate") == "count" else widget["field"]
        if extent is not None:
            answer = layer_statistics(layer.id(), field, extent=extent)
        elif selected_only:
            answer = layer_statistics(layer.id(), field, selected_only=True)
        else:
            answer = layer_statistics(layer.id(), field)
    except (ValueError, RuntimeError):
        return None
    statistics = (answer or {}).get("statistics") or {}
    value = (answer or {}).get("feature_count") if widget["aggregate"] == "count" else \
        statistics.get(key)
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _typed(value: Any) -> Any:
    """As ``_plain``, but a date, a time or a date and time stays a Qt object: a summary computes on them."""
    if isinstance(value, (QDate, QTime, QDateTime)):
        return value if value.isValid() else None
    return _plain(value)


def _feature_count(layer, selected_only: bool, extent, ahead) -> Optional[float]:
    """The features of the selection of a long layer, or inside ``extent``; None past the limit of a reading."""
    from qgis.core import QgsFeatureRequest
    from ..modules.long_reads import whole
    from ..public_api.introspection import MAX_STAT_FEATURES
    request = QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry).setNoAttributes()
    chosen = ahead.chosen if selected_only else None
    if selected_only and chosen is None:
        from ..qgis.selected_features import filter_selected
        filter_selected(request, layer)
    if extent is not None:
        request.setFilterRect(extent).setFlags(request.flags() | QgsFeatureRequest.Flag.ExactIntersect)
        request.setLimit(MAX_STAT_FEATURES + 1)

    @whole
    def gather(features):
        count = 0
        for feature in features:
            yield
            count += chosen is None or feature.id() in chosen
        return None if count > MAX_STAT_FEATURES else float(count)
    return ahead(request, gather)


def _field_values(widget: Dict[str, Any], selected_only: bool = False, *, extent=None, labels=False,
                  typed=False, ahead=None, then: Optional[Callable[[List[Any]], Any]] = None) -> Any:
    """Values in the filtered layer, optionally paired with their labels. Return None if the read is unavailable.

    ``typed``: dates and times as Qt objects (``_typed``), not their ISO text.
    ``ahead``: ``ahead(request, gather)``, which has a long layer read without holding the interface and gives what
    ``gather`` made of its features (``widgets_driver.Ahead``); ``ahead.context(fields)``: what its expressions are
    evaluated in; ``ahead.chosen``: the ids to keep of the layer, for its selection; None: they are asked for. None: read
    here.
    ``then``: what is made of the values, where they are read; None: the values."""
    from qgis.core import QgsFeatureRequest
    from ..modules.long_reads import whole
    from ..public_api.introspection import MAX_STAT_FEATURES, _refuse_web_service
    from ..qgis.feature_count import features_to_read
    layer = widget_layer(widget)
    if layer is None or is_point_cloud_layer(layer) or is_raster_layer(layer):  # points, pixels: no feature to read
        return None
    fields = layer.fields()
    index = fields.lookupField(widget.get("field", ""))
    data_text = widget.get("data_expression", "")
    label_text = widget.get("label_expression", "") if labels else ""
    if index < 0 and not data_text:
        return None
    try:
        _refuse_web_service(layer)
    except ValueError:
        return None
    # Counted already by who has a task read it
    count = -1 if extent is not None or ahead is not None else (
        layer.selectedFeatureCount() if selected_only else features_to_read(layer))
    if not isinstance(count, int) or count > MAX_STAT_FEATURES:
        return None
    # A count the provider does not know (-1, or -2 before counting) is read up to the limit, and refused beyond.
    request = QgsFeatureRequest().setLimit(MAX_STAT_FEATURES + 1)
    data = label = context = None
    if data_text or label_text:
        if ahead is None:
            from qgis.core import QgsExpressionContext, QgsExpressionContextUtils
            context = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(layer))
            context.setFields(fields)
        else:
            context = ahead.context(fields)
        if data_text:
            data = QgsExpression(data_text)
            if not data.prepare(context):
                return None
        if label_text:
            candidate = QgsExpression(label_text)
            if candidate.prepare(context):
                label = candidate
    expressions = tuple(expr for expr in (data, label) if expr is not None)
    if not any(expr.needsGeometry() for expr in expressions):
        request.setFlags(QgsFeatureRequest.Flag.NoGeometry)
    columns = {name for expr in expressions for name in expr.referencedColumns()}
    if not columns or QgsFeatureRequest.ALL_ATTRIBUTES not in columns:
        attributes = {index, *(fields.lookupField(name) for name in columns)}
        request.setSubsetOfAttributes(sorted(i for i in attributes if i >= 0))
    chosen = ahead.chosen if selected_only and ahead is not None else None
    if chosen is not None:
        request.setLimit(-1)  # the layer is read whole
    elif selected_only:
        from ..qgis.selected_features import filter_selected
        filter_selected(request, layer)
    if extent is not None:
        request.setFilterRect(extent).setFlags(request.flags() | QgsFeatureRequest.Flag.ExactIntersect)
    convert = _typed if typed else _plain

    @whole
    def gather(features):
        values = []
        for feature in features:
            yield
            if chosen is not None and feature.id() not in chosen:
                continue
            if context is not None:
                context.setFeature(feature)
            value = convert(data.evaluate(context) if data is not None else feature.attribute(index))
            if labels:
                values.append((value, _plain(label.evaluate(context)) if label is not None else None))
            else:
                values.append(value)
        if len(values) > MAX_STAT_FEATURES:
            return None
        return values if then is None else then(values)
    return gather(layer.getFeatures(request)) if ahead is None else ahead(request, gather)


def chart_bars(widget: Dict[str, Any], *, extent=None, ahead=None) -> Optional[List[Dict[str, Any]]]:
    """The bars of a chart widget on its layer as filtered now; None when they cannot be read (see _field_values)."""
    labeled = bool(widget.get("label_expression"))
    options = _reading_options(extent, ahead)
    if labeled:
        options["labels"] = True

    def bars_of(reading):
        values = [value for value, _label in reading] if labeled else reading
        if widget["mode"] == CATEGORIES:
            counts: Dict[Any, int] = {}
            for value in values:
                key = value if isinstance(value, (str, int, float, bool)) or value is None else str(value)
                counts[key] = counts.get(key, 0) + 1
            bars = category_bars(counts.items(), total=len(values))
        else:
            bars = histogram_bars(values)
        return label_bars(bars, reading, widget["mode"]) if labeled else bars
    return _field_values(widget, then=bars_of, **options)


# QVariant (Qt 5) and QMetaType (Qt 6) numbers of a date, a time and a date and time: the same in both.
_DATE_TYPES = (14, 15, 16)


def _value_type(definition) -> str:
    """The type of statistics of a field (``widget_types.NUMBER``, ``TEXT`` or ``DATE``): a boolean, a list or a
    blob is summed up as text, as the Statistical Summary panel of QGIS does with what is neither number nor date."""
    if definition.isNumeric():
        return NUMBER
    kind = definition.type()
    return DATE if int(getattr(kind, "value", kind)) in _DATE_TYPES else TEXT


def field_value_type(layer, field: str) -> str:
    """``_value_type`` of the field ``field`` of ``layer``; "" for a field it does not have (or an expression)."""
    index = layer.fields().lookupField(field) if field else -1
    return _value_type(layer.fields().at(index)) if index >= 0 else ""


def _finite(value: Any) -> Any:
    """A statistic of QGIS as JSON: NaN (no value to compute it on) is None."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _number_statistics(values: List[Any]) -> Dict[str, Any]:
    from qgis.core import QgsStatisticalSummary
    numbers = [number for number in (_number(value) for value in values) if number is not None]
    summary = QgsStatisticalSummary()  # every statistic: the default of the constructor from QGIS 3.28 to 4.x
    summary.calculate(numbers)
    found = dict(count=summary.count(), missing=len(values) - len(numbers))
    if numbers:  # without a number, QGIS gives NaN or 0 for the others: none is shown
        found.update(sum=summary.sum(), mean=summary.mean(), median=summary.median(), stdev=summary.stDev(),
                     stdev_sample=summary.sampleStDev() if len(numbers) > 1 else None, min=summary.min(),
                     max=summary.max(), range=summary.range(), minority=_plain(summary.minority()),
                     majority=_plain(summary.majority()), variety=summary.variety(), q1=summary.firstQuartile(),
                     q3=summary.thirdQuartile(), iqr=summary.interQuartileRange())
    return {key: _finite(value) for key, value in found.items()}


def _text_statistics(values: List[Any]) -> Dict[str, Any]:
    from qgis.core import QgsStringStatisticalSummary
    texts = [value if isinstance(value, str) else str(_plain(value)) for value in values if value is not None]
    summary = QgsStringStatisticalSummary()
    summary.calculate(texts)
    # Missing: the NULL values, as for numbers and dates (QGIS counts an empty text as missing too, not here); the
    # least and the greatest text are those of QGIS, which leaves an empty text out of them.
    found = dict(count=len(texts), distinct=summary.countDistinct(), missing=len(values) - len(texts))
    if texts:
        found.update(min=summary.min(), max=summary.max(), min_length=summary.minLength(),
                     max_length=summary.maxLength(), mean_length=summary.meanLength(), minority=summary.minority(),
                     majority=summary.majority())
    return {key: _finite(value) for key, value in found.items()}


def _date_statistics(values: List[Any]) -> Dict[str, Any]:
    from qgis.core import QgsDateTimeStatisticalSummary
    dates = [value for value in values if isinstance(value, (QDate, QTime, QDateTime))]
    summary = QgsDateTimeStatisticalSummary()
    summary.calculate(dates)
    found = dict(count=len(dates), distinct=summary.countDistinct(), missing=len(values) - len(dates))
    if dates:
        # QGIS keeps a date as a date and time at midnight, a time as one on its day 0: each is said as it was.
        sample = dates[0]
        if isinstance(sample, QDate):
            def said(moment):
                return moment.date().toString(Qt.DateFormat.ISODate)
        elif isinstance(sample, QTime):
            def said(moment):
                return moment.time().toString("HH:mm:ss")
        else:
            def said(moment):
                return moment.toString("yyyy-MM-dd HH:mm:ss")
        found.update(min=said(summary.min()), max=said(summary.max()), range=summary.range().seconds())
    return {key: _finite(value) for key, value in found.items()}


def _reading_options(extent, ahead) -> Dict[str, Any]:
    return {name: value for name, value in (("extent", extent), ("ahead", ahead)) if value is not None}


def summary_statistics(widget: Dict[str, Any], selected_only: bool = False, *, extent=None,
                       ahead=None) -> Optional[Dict[str, Any]]:
    """Every statistic of the field or expression of a summary widget on its layer as filtered now, over its
    selection or inside ``extent``, computed by QGIS as its Statistical Summary panel does (the classes of QGIS on the
    values ``_field_values`` reads: the same limits, the same refusals).

    Returns:
        None when its layer is gone; else ``{"type", "statistics", "features", "reason"}``: the type of its values
        (``NUMBER``, ``TEXT``, ``DATE``; "" while unknown), every statistic of that type by key, the features read,
        and why none could be read ("" when they were), in the words of the user (context AgentWidgets).
    """
    from ..public_api.introspection import MAX_STAT_FEATURES
    from ..qgis.source_capability_probe import capability_for_layer
    layer = widget_layer(widget)
    if layer is None:
        return None
    expression = widget.get("data_expression", "")
    value_type = "" if expression else field_value_type(layer, widget.get("field", ""))

    def unread(reason):
        return dict(type=value_type, statistics={}, features=None, reason=reason)

    if not expression and not value_type:
        return unread(_tr("The field {} is no longer in the layer.").format(widget.get("field", "")))
    capability = capability_for_layer(layer)
    if capability is not None and capability.is_remote_service:
        return unread(_tr("The statistics of a web service layer are not read: use a local copy of it."))

    def statistics(values):
        kind = value_type
        if expression:  # its type is that of the values it gives: numbers, dates, else text
            given = [value for value in values if value is not None]
            if given and all(_number(value) is not None for value in given):
                kind = NUMBER
            elif given and all(isinstance(value, (QDate, QTime, QDateTime)) for value in given):
                kind = DATE
            else:
                kind = TEXT
        read = {NUMBER: _number_statistics, TEXT: _text_statistics, DATE: _date_statistics}[kind]
        return dict(type=kind, statistics=read(values), features=len(values), reason="")
    found = _field_values(widget, selected_only, typed=True, then=statistics, **_reading_options(extent, ahead))
    if found is None:
        if expression and summary_expressions_problem(layer, expression):
            return unread(_tr("The widget expression is invalid."))
        return unread(_tr("More than {} features to read: filter the layer first.").format(
            f"{MAX_STAT_FEATURES:,}".replace(",", " ")))
    return found


def canvas_extent(layer, canvas):
    """The map rectangle expressed in the layer CRS, or None for a nonspatial layer or an unavailable map."""
    from qgis.core import QgsCoordinateTransform, QgsCsException
    try:
        if layer is None or canvas is None or not layer.isSpatial():
            return None
        transform = QgsCoordinateTransform(canvas.mapSettings().destinationCrs(), layer.crs(), QgsProject.instance())
        extent = transform.transformBoundingBox(canvas.extent())
        return extent if extent.isFinite() and not extent.isEmpty() else None
    except (QgsCsException, RuntimeError):
        return None


def range_reading(widget: Dict[str, Any], *, ahead=None) -> Optional[RangeReading]:
    """The field of a range widget on its layer as filtered now (read_range); None when it cannot be read (see
    _field_values)."""
    return _field_values(widget, then=lambda values: read_range(values, widget["minimum"], widget["maximum"]),
                         **_reading_options(None, ahead))


def other_filters(widget: Dict[str, Any], subset: Optional[str] = None) -> Tuple[str, ...]:
    """What else filters the layer of a range widget than the widget: the conditions of its filter that are not the
    widget's own, in a fixed order (its other widgets, the user, the agent).

    A condition is told by its text: the same text written by another panel, the user or the agent is the widget's
    too, and left out with it (a list of conditions cannot tell its copies apart).

    Args:
        subset: The filter to read, as ``filter_of`` gave it before; None: the filter of the layer now.
    """
    layer = widget_layer(widget)
    if subset is None:
        subset = filter_of(layer) if layer is not None else ""
    return rest_of_filter(subset, widget_conditions(widget, quote_field, value_quoter(layer)))


def filters_now(widget: Dict[str, Any]) -> bool:
    """Whether the filter of its layer holds every condition the widget applied (a widget that applies none: False):
    a chart's choice that filters the layer is a criterion, no longer a choice a selection elsewhere takes back.

    As ``other_filters``, by their text: the same condition written by someone else counts as the widget's."""
    layer = widget_layer(widget)
    if layer is None:
        return False
    own = widget_conditions(widget, quote_field, value_quoter(layer))
    if not own:
        return False  # its filter is not read: a chart without a choice applied, at each refresh
    held = conjuncts(filter_of(layer))
    return all(part in held for part in own)
