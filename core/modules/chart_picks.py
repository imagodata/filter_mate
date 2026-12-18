"""Chart choices as QGIS selection expressions and as the condition a choice applied by Filtrer writes; no QGIS."""
from typing import Any, Callable, Optional, Sequence, Tuple

Quote = Callable[[Any], str]


def _listed(field, values, quote_value):
    values = [value for value in values if value is not None]
    return f"{field} IN ({', '.join(quote_value(value) for value in values)})" if values else ""


def pick_expression(field: str, picked: Optional[dict], quote_field: Quote, quote_value: Quote) -> str:
    """The choice of one chart; an empty expression leaves the layer unconstrained.

    Category complements use the named values frozen at click time. Histogram endpoints round-trip as floats;
    only the last bin includes its upper endpoint. The caller supplies QGIS quoting for selection expressions.
    """
    if not picked:
        return ""
    field = quote_field(field)
    if "low" in picked and "high" in picked:
        low, high = repr(float(picked["low"])), repr(float(picked["high"]))
        return f"{field} >= {low} AND {field} {'<=' if picked.get('last') else '<'} {high}"
    values = picked.get("values", [])
    parts = []
    listed = _listed(field, values, quote_value)
    if listed:
        parts.append(listed)
    if None in values:
        parts.append(f"{field} IS NULL")
    if picked.get("others"):
        named = picked.get("named", [])
        listed = _listed(field, named, quote_value)
        if listed:
            nulls = f"AND {field} IS NOT NULL" if None in named else f"OR {field} IS NULL"
            parts.append(f"(NOT ({listed}) {nulls})")
        else:
            parts.append(f"{field} IS NOT NULL" if None in named else "1 = 1")
    return parts[0] if len(parts) == 1 else "(" + " OR ".join(parts) + ")" if parts else ""


def selection_expression(charts: Sequence[Tuple[str, Optional[dict]]], quote_field: Quote, quote_value: Quote) -> str:
    """Cross the nonempty choices of the charts of one host and layer with AND."""
    expressions = (pick_expression(field, picked, quote_field, quote_value) for field, picked in charts)
    return " AND ".join(f"({expression})" for expression in expressions if expression)


def picked_bars(bars, picked) -> list:
    """The indices of the bars a choice holds: categories by value ("others" by its flag), classes within its bounds."""
    if not picked:
        return []
    if "low" in picked and "high" in picked:
        return [index for index, bar in enumerate(bars)
                if "low" in bar and bar["low"] >= picked["low"] and bar["high"] <= picked["high"]]
    return [index for index, bar in enumerate(bars)
            if (picked.get("others", False) if bar.get("others") else bar.get("value") in picked.get("values", []))]


def picked_count(bars, picked) -> int:
    """The features of ``bars`` that a choice keeps."""
    return sum(bars[index]["count"] for index in picked_bars(bars, picked))
