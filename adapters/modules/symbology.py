"""The colours the map draws the values of a field with: what a chart or a list of a panel shows them in.

A panel reads the renderer of its layer, never writes it. Three readings, from the cheapest:

- a single symbol: its colour, for every value;
- categories (or graduated classes) on the very field of the widget: the colour of each category, without a feature
  read;
- anything else that draws features by their attributes (rules, categories on an expression, a renderer wrapped in
  clusters): the features themselves are asked, a few per value, in one bounded request, and a value takes the
  colour most of its features are drawn with.

A colour is ``"#rrggbb"``; None where the map says nothing clear (a value drawn in several colours without a
majority, hidden by its category or its rule, a heatmap). Data-defined colours are not evaluated: the colour of the
symbol is: its fill, or what rings it when the fill is blank (white): its stroke, or another layer of the symbol,
unless that is the ink of an outline. The scale ranges of rules are not either: a colour does not change with the zoom.
"""
import logging
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from qgis.core import QgsExpressionContext, QgsExpressionContextUtils, QgsFeatureRequest, QgsRenderContext
from qgis.PyQt.QtCore import Qt

logger = logging.getLogger("FilterMate.Modules")

SAMPLE = 12  # the features asked per value: enough for a majority, a handful of symbols evaluated
SCAN = 20_000  # the features one reading goes through at most, on the main thread
BUDGET = 0.25  # and the seconds it may take there (a slow provider): what is read by then is what is known
MAJORITY = 0.5  # a value drawn in several colours takes one only when more than this share of its features has it
_FAINT = 25  # the alpha under which a symbol layer draws nothing a chart can show
# A symbol with a white fill ringed in a colour is seen in the colour of the ring (asked on 21/12/2026: symbols drawn
# by status, a white fill and a dashed outline of the colour of the status, gave white bars). A fill is blank when it
# is near white (saturation under _BLANK_SATURATION, value over _BLANK_VALUE). What rings it is seen unless it is
# blank too, or the ink of an outline: dark (value under _INK_VALUE) and no colour (saturation under
# _RING_SATURATION), as the default outline of QGIS (35, 35, 35). A lighter grey is a code as a colour is: the status
# drawn with a grey dashed ring (158, 158, 158) gave a white bar still (review of 21/12/2026).
_BLANK_SATURATION, _BLANK_VALUE = 0.08, 0.92
_RING_SATURATION, _INK_VALUE = 0.25, 0.4
# Renderers that draw another one (clusters, displacement, inverted polygons, merged features).
_WRAPPERS = ("pointCluster", "pointDisplacement", "invertedPolygonRenderer", "mergedFeatureRenderer")


def _renderer(layer):
    """The renderer that gives the features of ``layer`` their symbols, unwrapped; None without one."""
    try:
        renderer = layer.renderer()
        for _depth in range(4):
            embedded = getattr(renderer, "embeddedRenderer", None)
            if renderer is None or renderer.type() not in _WRAPPERS or not callable(embedded):
                break
            renderer = embedded()
        return renderer
    except (RuntimeError, AttributeError):
        return None


def _style(part, name):
    """A pen or brush style of a symbol layer; None for a layer without that setting."""
    read = getattr(part, name, None)
    try:
        return read() if callable(read) else None
    except (RuntimeError, TypeError):
        return None


def _seen(part, name):
    """The colour ``part`` gives by ``name`` when it draws something a chart can show (valid, not faint); else None."""
    read = getattr(part, name, None)
    color = read() if callable(read) else None
    return color if color is not None and color.isValid() and color.alpha() > _FAINT else None


def _is_blank(color) -> bool:
    return color.hsvSaturationF() < _BLANK_SATURATION and color.valueF() > _BLANK_VALUE


def _rings(color) -> bool:
    """``color`` around or over a blank fill says something: neither blank itself nor the ink of an outline."""
    ink = color.hsvSaturationF() < _RING_SATURATION and color.valueF() < _INK_VALUE
    return not ink and not _is_blank(color)


def _stroked(part, stroke) -> bool:
    """The stroke of ``part`` is drawn: with a pen style (``stroke``) whatever its width, 0 being a hairline; without
    one (an SVG, a font marker), only with a width."""
    if stroke is not None:
        return True
    width = _style(part, "strokeWidth")
    return width is None or width > 0


def _part_seen(part):
    """The colour (a QColor) one symbol layer draws with: its fill unless it has none (an outline only), else its
    stroke unless it has none; None when it draws nothing a chart can show. A blank fill (near white) ringed by its
    stroke is seen in the colour of the stroke (``_rings``)."""
    brush, stroke, pen = _style(part, "brushStyle"), _style(part, "strokeStyle"), _style(part, "penStyle")
    if brush is None and stroke is None and pen is not None:  # a line
        fills, rings = (), (() if pen == Qt.PenStyle.NoPen else ("color",))
    else:
        fills = () if brush == Qt.BrushStyle.NoBrush else ("color", "fillColor")
        rings = () if stroke == Qt.PenStyle.NoPen else ("strokeColor",)
    for name in fills + rings:
        color = _seen(part, name)
        if color is None:
            continue
        if name in fills and rings and _is_blank(color):
            ring = _seen(part, rings[0])
            if ring is not None and _stroked(part, stroke) and _rings(ring):
                return ring
        return color
    return None


def _part_color(part) -> Optional[str]:
    """``_part_seen`` as ``"#rrggbb"``."""
    color = _part_seen(part)
    return None if color is None else color.name()


def symbol_color(symbol) -> Optional[str]:
    """The colour a symbol is seen in: that of its first layer that draws something (its fill, else its stroke; its
    stroke too when its fill is blank and ringed by it). A first layer that is blank takes the colour of the next
    layer that rings it (an outline drawn as a line layer, a dot in a white disc); blank when none does."""
    if symbol is None:
        return None
    try:
        count = symbol.symbolLayerCount()
        blank = None
        for index in range(count):
            part = symbol.symbolLayer(index)
            if not part.enabled():
                continue
            color = _part_seen(part)
            if color is None:
                continue
            if blank is None and not _is_blank(color) or blank is not None and _rings(color):
                return color.name()
            blank = color if blank is None else blank
        if blank is not None:
            return blank.name()
        if count:
            return None  # every layer is off, transparent or without pen and brush
        color = symbol.color()
        return color.name() if color.isValid() and color.alpha() > _FAINT else None
    except (RuntimeError, AttributeError, TypeError):
        return None


def _key(value) -> str:
    """A value as a categorized renderer looks it up (QVariant::toString; NULL is the empty text). A date or a time
    is its ISO text without milliseconds, as a widget holds it (``agent_widgets._plain``), on both sides."""
    from ..agent.agent_widgets import _plain
    value = _plain(value)
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    return str(value)


def _names(layer, attribute: str, field: str, expression: str = "") -> bool:
    """Whether the class attribute of a renderer is the field (or the expression) of a widget: the same name, or
    two spellings the layer reads as one field (``Type`` and ``type`` may be two)."""
    attribute = (attribute or "").strip()
    if not attribute:
        return False
    if expression and attribute == expression.strip():
        return True
    if not field:
        return False
    bare = attribute[1:-1].replace('""', '"') if len(attribute) > 1 and attribute[0] == attribute[-1] == '"' \
        else attribute
    if bare == field:
        return True
    if bare.casefold() != field.casefold():
        return False
    fields = layer.fields()
    return fields.lookupField(bare) >= 0 and fields.lookupField(bare) == fields.lookupField(field)


def layer_color(layer) -> Optional[str]:
    """The colour of a layer drawn with one symbol; None for any other renderer."""
    renderer = _renderer(layer)
    try:
        if renderer is None or renderer.type() != "singleSymbol":
            return None
        return symbol_color(renderer.symbol())
    except (RuntimeError, AttributeError):
        return None


def _category_colors(renderer) -> Dict[str, Optional[str]]:
    """``{value as text: colour}`` of a categorized renderer; a category hidden in the legend has no colour. Of two
    categories of one value, the last is the one QGIS draws with."""
    colors: Dict[str, Optional[str]] = {}
    categories = renderer.categories()  # kept while its symbols are read: they belong to these copies
    for category in categories:
        color = symbol_color(category.symbol()) if category.renderState() else None
        value = category.value()
        for item in (value if isinstance(value, (list, tuple)) else [value]):
            colors[_key(item)] = color
    del categories
    return colors


_FILTERED, _INACTIVE, _RENDERED = range(3)


def _rule_symbols(root, feature, context) -> list:
    """The symbols the rules under ``root`` draw ``feature`` with, in the order QGIS draws them (the last above), as
    its ``Rule::renderFeature`` chooses them: every rule that keeps the feature and its rules under it; the rules
    ELSE of a level only when no other rule of it keeps the feature. A rule unticked in the legend draws nothing,
    nor the rules under it, and still keeps its features from ELSE; a rule without a symbol whose rules draw nothing
    does not. (``symbolsForFeature`` of QGIS adds the symbol of ELSE to every feature.)"""
    drawn: list = []
    _rule_result(root, feature, context, drawn, top=True)
    return drawn


def _rule_result(rule, feature, context, drawn, top=False) -> int:
    if not top:
        if not rule.isElse() and not rule.isFilterOK(feature, context):
            return _FILTERED
        if not rule.active():
            return _INACTIVE
    symbol = None if top else rule.symbol()
    rendered = symbol is not None
    if rendered:
        drawn.append(symbol)
    matched, otherwise = False, []
    for child in rule.children():
        if child.isElse():
            otherwise.append(child)
            continue
        result = _rule_result(child, feature, context, drawn)
        matched = matched or result != _FILTERED
        rendered = rendered or result == _RENDERED
    if not matched:
        for child in otherwise:
            result = _rule_result(child, feature, context, drawn)
            matched = matched or result != _FILTERED
            rendered = rendered or result == _RENDERED
    if rendered:
        return _RENDERED
    return _INACTIVE if matched else _FILTERED


def _sampled(layer, renderer, field: str, wanted: Sequence[Any]) -> Dict[Any, Optional[str]]:
    """The colour most of the features of each wanted value are drawn with, read in one request of the layer as it is
    filtered now (``SCAN`` features at most, ``SAMPLE`` symbols per value). A value without a feature read is left
    out; one drawn without a majority colour, or not drawn, is None."""
    from ..agent.agent_widgets import _plain
    fields = layer.fields()
    index = fields.lookupField(field)
    if index < 0 or not wanted:
        return {}
    rules = renderer.type() == "RuleRenderer"
    context = QgsRenderContext()
    if rules:
        context.setRendererScale(0)  # every rule is prepared, whatever its scales
    # Any other renderer keeps a scale: at 0 QGIS counts features, and gives a class unticked in the legend its symbol.
    expressions = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(layer))
    expressions.setFields(fields)
    context.setExpressionContext(expressions)
    drawer = renderer.clone()  # startRender prepares the rules: never on the renderer the canvas draws with
    request = QgsFeatureRequest().setLimit(SCAN)
    used = set(drawer.usedAttributes(context))
    if QgsFeatureRequest.ALL_ATTRIBUTES not in used:
        columns = {index} | {fields.lookupField(name) for name in used}
        request.setSubsetOfAttributes(sorted(column for column in columns if column >= 0))
    if not drawer.filterNeedsGeometry():
        request.setFlags(QgsFeatureRequest.Flag.NoGeometry)
    tallies: Dict[Any, Dict[Optional[str], int]] = {value: {} for value in wanted}
    left = len(tallies)
    deadline = time.monotonic() + BUDGET
    drawer.startRender(context, fields)
    try:
        for read, feature in enumerate(layer.getFeatures(request)):
            if read % 256 == 255 and time.monotonic() > deadline:
                break
            value = _plain(feature.attribute(index))
            if not isinstance(value, (str, int, float, bool)) and value is not None:
                value = str(value)
            tally = tallies.get(value)
            if tally is None:
                continue
            seen = sum(tally.values())
            if seen >= SAMPLE:
                continue
            context.expressionContext().setFeature(feature)
            symbols = (_rule_symbols(drawer.rootRule(), feature, context) if rules
                       else drawer.originalSymbolsForFeature(feature, context))
            color = symbol_color(symbols[-1]) if symbols else None  # the one drawn above the others
            tally[color] = tally.get(color, 0) + 1
            if seen + 1 == SAMPLE:
                left -= 1
                if not left:
                    break
    finally:
        drawer.stopRender(context)
    colors: Dict[Any, Optional[str]] = {}
    for value, tally in tallies.items():
        if tally:
            color, count = max(tally.items(), key=lambda item: item[1])
            colors[value] = color if count > MAJORITY * sum(tally.values()) else None
    return colors


def value_colors(layer, field: str, values: Sequence[Any], expression: str = "") -> Tuple[Dict[Any, Optional[str]], bool]:
    """The colours of ``values`` of a field (or of the expression of a widget) on the map.

    Returns:
        ``({value: colour or None}, whole)``. ``whole`` is False when the features were asked: a value absent from
        the answer had no feature read in the layer as it is filtered now, and may have one under another filter
        (or the reading failed, and may not next time).
    """
    renderer = _renderer(layer)
    if renderer is None:
        return {}, True
    try:
        kind = renderer.type()
        if kind == "singleSymbol":
            color = symbol_color(renderer.symbol())
            return {value: color for value in values}, True
        if kind == "categorizedSymbol" and _names(layer, renderer.classAttribute(), field, expression):
            known = _category_colors(renderer)
            return {value: known.get(_key(value), known.get("")) for value in values}, True
        if kind in ("heatmapRenderer", "nullSymbol", "embeddedSymbol") or not field:
            return {}, True
        try:
            from ..public_api.introspection import _refuse_web_service
            _refuse_web_service(layer)
        except ValueError:
            return {}, True  # a web service is not read for a colour
        # NaN is no key: it never equals the value it was asked with.
        return _sampled(layer, renderer, field, [value for value in values if value == value]), False
    except (RuntimeError, AttributeError, TypeError, ValueError):
        logger.debug("The colours of %s could not be read", field or expression, exc_info=True)
        return {}, False


def bin_colors(layer, field: str, bins: Sequence[Tuple[float, float]], expression: str = "") -> List[Optional[str]]:
    """The colours of the numeric classes ``bins`` (low, high): those of a graduated renderer on the same field (the
    class the middle of the bin falls in), the colour of a single symbol; None each otherwise."""
    renderer = _renderer(layer)
    nothing: List[Optional[str]] = [None] * len(bins)
    if renderer is None:
        return nothing
    try:
        kind = renderer.type()
        if kind == "singleSymbol":
            return [symbol_color(renderer.symbol())] * len(bins)
        if kind != "graduatedSymbol" or not _names(layer, renderer.classAttribute(), field, expression):
            return nothing
        ranges = renderer.ranges()  # kept while its symbols are read
        classes = [(item.lowerValue(), item.upperValue(), symbol_color(item.symbol()) if item.renderState() else None)
                   for item in ranges]
        del ranges
        colors = []
        for low, high in bins:
            middle = (float(low) + float(high)) / 2
            colors.append(next((color for lower, upper, color in classes if lower <= middle <= upper), None))
        return colors
    except (RuntimeError, AttributeError, TypeError, ValueError):
        logger.debug("The class colours of %s could not be read", field or expression, exc_info=True)
        return nothing
