"""Selected counts projected onto an unchanged total chart layout."""
import bisect
from collections import Counter
from typing import Any, Iterable, List, Sequence

from .widget_types import CATEGORIES, _number


def selected_counts(bars: Sequence[dict], mode: str, values: Iterable[Any]) -> List[int]:
    """Count selected values in the total's categories/others or exact half-open histogram intervals."""
    if mode == CATEGORIES:
        counts = Counter(value if isinstance(value, (str, int, float, bool)) or value is None else str(value)
                         for value in values)
        named = {bar.get("value") for bar in bars if not bar.get("others")}
        rest = sum(count for value, count in counts.items() if value not in named)
        return [rest if bar.get("others") else counts[bar.get("value")] for bar in bars]
    counts = [0] * len(bars)
    lows = [bar["low"] for bar in bars]
    for value in values:
        number = _number(value)
        if number is None:
            continue
        index = bisect.bisect_right(lows, number) - 1
        if index >= 0 and (number < bars[index]["high"] or index == len(bars) - 1 and number <= bars[index]["high"]):
            counts[index] += 1
    return counts
