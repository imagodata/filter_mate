# -*- coding: utf-8 -*-
"""The widgets of the agent in QGIS: kept in the project file, read from the layers, applied as filters."""
from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from qgis.core import QgsExpression, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QCoreApplication, Qt

from ...core.agent.widgets import (
    CATEGORIES, CHART, MAX_VALUES, RANGE, STAT, VALUES, WidgetError, category_bars, conjuncts, dumps, histogram_bars,
    RangeReading, label_bars, layer_conditions, make, parse, read_range, recomposed, reflected, rest_of_filter,
    widget_conditions,
)
from ...core.modules import kinds
from ...core.modules.domains import refreshed_domain
from ...core.modules.widget_types import MAX_TITLE, MAX_WIDGET_EXPRESSION, _number

logger = logging.getLogger("FilterMate.agent")

SCOPE = "FilterMateAgent"
KEY = "widgets"
SOURCE = "FilterMate widget"


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentWidgets", text)


def read_widgets(project=None) -> List[Dict[str, Any]]:
    project = project or QgsProject.instance()
    stored, _found = project.readEntry(SCOPE, KEY, "")
    return parse(stored)


def write_widgets(widgets: Sequence[Dict[str, Any]], project=None) -> None:
    """Keep ``widgets`` in the project, saved with it."""
    project = project or QgsProject.instance()
    if list(widgets) == read_widgets(project):
        return
    saved = project.writeEntry(SCOPE, KEY, dumps(widgets)) if widgets else project.removeEntry(SCOPE, KEY)
    if saved is False:
        raise WidgetError(_tr("The dashboard could not be saved in the project."))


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
    return lambda value: sql_string_literal(value) if isinstance(value, str) else quote_value(value)


def widget_layer(widget: Dict[str, Any]) -> Optional[QgsVectorLayer]:
    layer = QgsProject.instance().mapLayer(widget.get("layer_id", ""))
    return layer if isinstance(layer, QgsVectorLayer) and layer.isValid() else None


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


def _vector(reference: str) -> QgsVectorLayer:
    from ..public_api.introspection import _vector_layer, _refuse_web_service
    try:
        layer = _vector_layer(reference)
    except ValueError as exc:
        raise WidgetError(str(exc)) from None
    if layer is None:
        raise WidgetError(f"No vector layer {reference!r} in the project: see list_layers.")
    try:
        _refuse_web_service(layer)
    except ValueError as exc:
        raise WidgetError(str(exc)) from None
    return layer


def create(kind: str, layer: str, field: str = "", title: str = "", aggregate: str = "",
           shape: str = "", scope: str = "", data_expression: str = "",
           label_expression: str = "") -> Dict[str, Any]:
    """Create and store a widget for the Agent tool."""
    widgets = read_widgets()
    widget = prepare_widget(widgets, kind, layer, field, title, aggregate, shape, scope, data_expression, label_expression)
    write_widgets(widgets + [widget])
    return widget


def prepare_widget(widgets, kind, layer, field="", title="", aggregate="", shape="", scope="",
                   data_expression="", label_expression=""):
    """Read the current layer and validate a dashboard widget before storing it."""
    target = _vector(layer)
    index = target.fields().lookupField(field) if field else -1
    if field and index < 0:
        raise WidgetError(f"No field {field!r} in {target.name()!r}: see describe_layer.")
    if kind in (RANGE, VALUES) and index < 0:
        raise WidgetError(f"A {kind} widget needs a field.")
    definition = target.fields().at(index) if index >= 0 else None
    if definition is not None and kind in (RANGE, STAT) and (kind == RANGE or aggregate not in ("", "count")) \
            and not definition.isNumeric():
        raise WidgetError(f"{field!r} is not numeric: use a values widget, or count.")
    options = _field_options(kind, target, index)
    if kind == CHART:
        options["numeric"] = definition is not None and definition.isNumeric()
    if kind in (CHART, STAT):
        options.update(summary_expressions(target, data_expression, label_expression if kind == CHART else ""))
    return make(widgets, kind, target.id(), target.name(), title=title,
                field=definition.name() if definition is not None else "", aggregate=aggregate,
                shape=shape, scope=scope, **options)


def _field_options(kind, layer, index):
    if kind == RANGE:
        low, high = _plain(layer.minimumValue(index)), _plain(layer.maximumValue(index))
        return dict(minimum=low, maximum=high, integer=isinstance(low, int) and isinstance(high, int))
    if kind == VALUES:
        return dict(values=[_plain(value) for value in layer.uniqueValues(index, MAX_VALUES + 1)])
    return {}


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


def edit_summary(row, description):
    """Rebuild a dashboard chart or stat with its existing identity and source."""
    layer = widget_layer(row)
    if layer is None:
        raise WidgetError(QCoreApplication.translate("AgentChat", "Its layer is no longer in the project."))
    field = description.get("field") or ""
    index = layer.fields().lookupField(field) if field else -1
    if field and index < 0:
        raise WidgetError(_tr("The widget expression is invalid."))
    definition = layer.fields().at(index) if index >= 0 else None
    options = summary_expressions(layer, description.get("data_expression", ""), description.get("label_expression", ""))
    numeric = definition is not None and definition.isNumeric()
    if row["kind"] == STAT and description["aggregate"] != "count" and not (numeric or options["data_expression"]):
        raise WidgetError(_tr("This widget needs a numeric field or expression."))
    base = {key: row[key] for key in ("id", "kind", "layer_id", "layer_name")}
    base.update(title=description["title"], field=definition.name() if definition is not None else "")
    updated = kinds.get(row["kind"]).make(base, numeric=numeric, aggregate=description.get("aggregate", ""),
                                         shape=description.get("shape", ""), scope=description.get("scope", ""), **options)
    if row.get("applied_pick"):
        if updated["field"] != row["field"]:
            raise WidgetError(_tr("Clear this widget's filter before changing its field."))
        updated["applied_pick"] = row["applied_pick"]
    return updated


def edit_widget(widgets, row, description):
    """Edit a dashboard card while retaining its identity and the compatible filter choice."""
    if row["kind"] in (CHART, STAT):
        return edit_summary(row, description)
    title = description["title"].strip()[:MAX_TITLE]
    if description["field"] == row["field"]:
        return dict(row, title=title)
    updated = prepare_widget([item for item in widgets if item["id"] != row["id"]],
                             row["kind"], row["layer_id"], field=description["field"], title=title)
    return dict(updated, id=row["id"])


def refresh_widget_domain(row):
    """Update a range or list from today's visible data and retain its known options."""
    layer = widget_layer(row)
    index = layer.fields().lookupField(row["field"]) if layer is not None else -1
    if index < 0:
        raise WidgetError(_tr("The widget field is no longer available."))
    if row["kind"] == RANGE and not layer.fields().at(index).isNumeric():
        raise WidgetError(_tr("This widget needs a numeric field or expression."))
    options = _field_options(row["kind"], layer, index)
    if row["kind"] == RANGE:
        low, high = _number(options["minimum"]), _number(options["maximum"])
        if low is None or high is None:
            return row
        options.update(minimum=low, maximum=high)
    return refreshed_domain(row, dict(row, **options))


# The last filter a widget wrote on a layer: {layer id: (what it asked, what the layer then held)}. A backend may hand
# back the text of a filter written another way (server dialect: brackets, numbers, N'..'): as long as the layer holds
# what it held then, the filter is read as it was asked, so that the conditions of the widgets are found in it.
_WRITTEN: Dict[str, Tuple[str, str]] = {}


def filter_of(layer) -> str:
    """The filter of a layer in the words the widgets wrote it with."""
    held = layer.subsetString() or ""
    asked, answered = _WRITTEN.get(layer.id(), ("", None))
    return asked if held == answered and asked else held


def writes_filter(before: Sequence[Dict[str, Any]], after: Sequence[Dict[str, Any]], layer_id: str) -> bool:
    """Whether the widgets of a layer write other conditions into its filter once ``before`` becomes ``after``: what
    ``apply_layer`` would then change in the filter of the layer."""
    return (layer_conditions(before, layer_id, quote_field, quote_value)
            != layer_conditions(after, layer_id, quote_field, quote_value))


def apply_layer(before: Sequence[Dict[str, Any]], after: Sequence[Dict[str, Any]], layer_id: str,
                public_api=None, unique: bool = False) -> str:
    """Filter a layer as its widgets say now, once they were ``before``: "" when done, else why not (for the user).

    The conditions the widgets of the layer wrote into its filter before are replaced by the ones they write now, and
    every other condition of that filter (the user's, the agent's) stays as it is (core.agent.widgets.recomposed).
    ``unique``: a condition the filter holds already is not written again (a filter restored with the widgets).
    """
    layer = QgsProject.instance().mapLayer(layer_id)
    if not isinstance(layer, QgsVectorLayer):
        return _tr("The layer of this widget is no longer in the project.")
    current = filter_of(layer)
    quote = value_quoter(layer)
    expression = recomposed(current, layer_conditions(before, layer_id, quote_field, quote),
                            layer_conditions(after, layer_id, quote_field, quote), unique)
    if expression == current:
        return ""
    if layer.isEditable():
        return _tr("The layer is being edited: save or discard its edits to filter it.")
    named = QgsProject.instance().mapLayersByName(layer.name())
    try:
        if public_api is not None and len(named) == 1:
            done = public_api.apply_filter(layer.name(), expression, SOURCE)
        else:
            done = layer.setSubsetString(expression)
    except Exception:  # the widget says it failed; the details go to the log
        logger.exception("Widget filter failed on %s", layer.name())
        done = False
    if done:
        _WRITTEN[layer_id] = (expression, layer.subsetString() or "")
        return ""
    return _tr("The filter of this widget was refused by the layer.")


def release_layer(layer_id: str, project=None) -> bool:
    """The widgets of a layer let go of what its filter no longer holds (a filter cleared or replaced since): written to
    the project; True when one changed."""
    layer = QgsProject.instance().mapLayer(layer_id)
    if not isinstance(layer, QgsVectorLayer):
        return False
    widgets = read_widgets(project)
    now = reflected(widgets, layer_id, filter_of(layer), quote_field, value_quoter(layer))
    if now == widgets:
        return False
    write_widgets(now, project)
    return True


def stat_value(widget: Dict[str, Any], selected_only: bool = False, *, extent=None) -> Optional[float]:
    """The number of a stat widget on its layer as filtered now; None when it cannot be computed."""
    layer = widget_layer(widget)
    if layer is None:
        return None
    if widget.get("aggregate") == "count" and not selected_only and extent is None:
        # featureCount() of a web service can ask its server, on the main thread, at each refresh: not read.
        from ..qgis.feature_count import exact_feature_count
        from ..qgis.source_capability_probe import counts_cheaply
        count = exact_feature_count(layer) if counts_cheaply(layer) else None
        return float(count) if isinstance(count, int) and count >= 0 else None
    from ..public_api.introspection import layer_statistics
    key = {"min": "minimum", "max": "maximum"}.get(widget["aggregate"], widget["aggregate"])
    if widget["aggregate"] != "count" and widget.get("data_expression"):
        from ..public_api.introspection import _Series
        values = _field_values(widget, selected_only, extent=extent)
        if values is None:
            return None
        series = _Series(numeric=True)
        for value in values:
            series.add(_number(value))
        return series.summary().get(key)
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


def _field_values(widget: Dict[str, Any], selected_only: bool = False, *, extent=None, labels=False) -> Optional[List[Any]]:
    """Values in the filtered layer, optionally paired with their labels. Return None if the read is unavailable."""
    from qgis.core import QgsFeatureRequest
    from ..public_api.introspection import MAX_STAT_FEATURES, _refuse_web_service
    from ..qgis.feature_count import features_to_read
    layer = widget_layer(widget)
    if layer is None:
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
    count = -1 if extent is not None else (layer.selectedFeatureCount() if selected_only else features_to_read(layer))
    if not isinstance(count, int) or count > MAX_STAT_FEATURES:
        return None
    # A count the provider does not know (-1, or -2 before counting) is read up to the limit, and refused beyond.
    request = QgsFeatureRequest().setLimit(MAX_STAT_FEATURES + 1)
    data = label = context = None
    if data_text or label_text:
        from qgis.core import QgsExpressionContext, QgsExpressionContextUtils
        context = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(layer))
        context.setFields(fields)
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
    if selected_only:
        from ..qgis.selected_features import filter_selected
        filter_selected(request, layer)
    if extent is not None:
        request.setFilterRect(extent).setFlags(request.flags() | QgsFeatureRequest.Flag.ExactIntersect)
    values = []
    for feature in layer.getFeatures(request):
        if context is not None:
            context.setFeature(feature)
        value = _plain(data.evaluate(context) if data is not None else feature.attribute(index))
        if labels:
            values.append((value, _plain(label.evaluate(context)) if label is not None else None))
        else:
            values.append(value)
    return None if len(values) > MAX_STAT_FEATURES else values


def chart_bars(widget: Dict[str, Any], *, extent=None) -> Optional[List[Dict[str, Any]]]:
    """The bars of a chart widget on its layer as filtered now; None when they cannot be read (see _field_values)."""
    labeled = bool(widget.get("label_expression"))
    options = {"extent": extent} if extent is not None else {}
    if labeled:
        options["labels"] = True
    reading = _field_values(widget, **options)
    if reading is None:
        return None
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


def range_reading(widget: Dict[str, Any]) -> Optional[RangeReading]:
    """The field of a range widget on its layer as filtered now (read_range); None when it cannot be read (see
    _field_values)."""
    values = _field_values(widget)
    return None if values is None else read_range(values, widget["minimum"], widget["maximum"])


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
