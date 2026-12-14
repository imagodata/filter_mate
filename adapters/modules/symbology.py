"""The colours the map draws the values of a field with: what a chart or a list of a panel shows them in.

A panel reads the renderer of its layer, never writes it. Three readings, from the cheapest:

- a single symbol: its colour, for every value;
- categories (or graduated classes) on the very field of the widget: the colour of each category, without a feature
  read;
- anything else that draws features by their attributes (rules, categories on an expression, a renderer wrapped in
  clusters): the features themselves are asked, a few per value, in one bounded request, and a value takes the
  colour most of its features are drawn with.

A colour is ``"#rrggbb"``; None where the map says nothing clear (a value drawn in several colours without a
majority, hidden by its category, a heatmap). Data-defined colours are not evaluated: the colour of the symbol is.
"""
import logging
from typing import Any, Dict, List, Optional, Sequence, Tuple

from qgis.core import QgsExpressionContext, QgsExpressionContextUtils, QgsFeatureRequest, QgsRenderContext

logger = logging.getLogger("FilterMate.Modules")

SAMPLE = 12  # the features asked per value: enough for a majority, a handful of symbols evaluated
SCAN = 20_000  # the features one reading goes through at most, on the main thread
MAJORITY = 0.5  # a value drawn in several colours takes one only when more than this share of its features has it
_FAINT = 25  # the alpha under which a symbol layer draws nothing a chart can show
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


def symbol_color(symbol) -> Optional[str]:
    """The colour a symbol is seen in: that of its first layer that draws something (its fill, else its stroke)."""
    if symbol is None:
        return None
    try:
        for index in range(symbol.symbolLayerCount()):
            part = symbol.symbolLayer(index)
            if not part.enabled():
                continue
            for name in ("color", "fillColor", "strokeColor"):
                read = getattr(part, name, None)
                color = read() if callable(read) else None
                if color is not None and color.isValid() and color.alpha() > _FAINT:
                    return color.name()
        color = symbol.color()
        return color.name() if color.isValid() and color.alpha() > _FAINT else None
    except (RuntimeError, AttributeError, TypeError):
        return None


def _key(value) -> str:
    """A value as a categorized renderer looks it up (QVariant::toString; NULL is the empty text)."""
    if value is None:
        return ""
    is_null = getattr(value, "isNull", None)
    if callable(is_null) and is_null():
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    return str(value)


def _names(attribute: str, field: str, expression: str = "") -> bool:
    """Whether the class attribute of a renderer is the field (or the expression) of a widget."""
    attribute = (attribute or "").strip()
    if not attribute:
        return False
    if expression and attribute == expression.strip():
        return True
    if not field:
        return False
    bare = attribute[1:-1].replace('""', '"') if len(attribute) > 1 and attribute[0] == attribute[-1] == '"' \
        else attribute
    return bare.casefold() == field.casefold()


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
    """``{value as text: colour}`` of a categorized renderer; a category hidden in the legend has no colour."""
    colors: Dict[str, Optional[str]] = {}
    categories = renderer.categories()  # kept while its symbols are read: they belong to these copies
    for category in categories:
        color = symbol_color(category.symbol()) if category.renderState() else None
        value = category.value()
        for item in (value if isinstance(value, (list, tuple)) else [value]):
            colors.setdefault(_key(item), color)
    del categories
    return colors


def _rule_symbols(rule, feature, context) -> list:
    """The symbols of the first rules of a rule tree that keep ``feature``, the deepest first; the rule ELSE of a
    level when no other of its rules does. (``symbolsForFeature`` of QGIS adds the symbol of ELSE to every feature.)"""
    found, otherwise = [], []
    for child in rule.children():
        if not child.active():
            continue
        if child.isElse():
            otherwise.append(child)
            continue
        if child.isFilterOK(feature, context):
            deeper = _rule_symbols(child, feature, context)
            symbol = child.symbol()
            found += deeper or ([symbol] if symbol is not None else [])
    if not found:
        for child in otherwise:
            deeper = _rule_symbols(child, feature, context)
            symbol = child.symbol()
            found += deeper or ([symbol] if symbol is not None else [])
    return found


def _sampled(layer, renderer, field: str, wanted: Sequence[Any]) -> Dict[Any, Optional[str]]:
    """The colour most of the features of each wanted value are drawn with, read in one request of the layer as it is
    filtered now (``SCAN`` features at most, ``SAMPLE`` symbols per value). A value without a feature read is left
    out; one drawn without a majority colour, or not drawn, is None."""
    from ..agent.agent_widgets import _plain
    fields = layer.fields()
    index = fields.lookupField(field)
    if index < 0 or not wanted:
        return {}
    context = QgsRenderContext()
    context.setRendererScale(0)  # every scale: a colour does not change with the zoom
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
    rules = drawer.type() == "RuleRenderer"
    drawer.startRender(context, fields)
    try:
        for feature in layer.getFeatures(request):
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
            color = symbol_color(symbols[0]) if symbols else None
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
        the answer had no feature in the layer as it is filtered now, and may have one under another filter.
    """
    renderer = _renderer(layer)
    if renderer is None:
        return {}, True
    try:
        kind = renderer.type()
        if kind == "singleSymbol":
            color = symbol_color(renderer.symbol())
            return {value: color for value in values}, True
        if kind == "categorizedSymbol" and _names(renderer.classAttribute(), field, expression):
            known = _category_colors(renderer)
            return {value: known.get(_key(value), known.get("")) for value in values}, True
        if kind in ("heatmapRenderer", "nullSymbol", "embeddedSymbol") or not field:
            return {}, True
        try:
            from ..public_api.introspection import _refuse_web_service
            _refuse_web_service(layer)
        except ValueError:
            return {}, True  # a web service is not read for a colour
        return _sampled(layer, renderer, field, list(values)), False
    except (RuntimeError, AttributeError, TypeError, ValueError):
        logger.debug("The colours of %s could not be read", field or expression, exc_info=True)
        return {}, True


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
        if kind != "graduatedSymbol" or not _names(renderer.classAttribute(), field, expression):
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
