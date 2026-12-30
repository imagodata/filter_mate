"""Selected counts projected onto an unchanged total chart layout."""
from bisect import bisect_left, bisect_right
from collections import Counter
from typing import Any, Iterable, List, Sequence

from .widget_types import CATEGORIES, _numbers


def selected_counts(bars: Sequence[dict], mode: str, values: Iterable[Any]) -> List[int]:
    """Count selected values in the total's categories/others or exact half-open histogram intervals."""
    if mode == CATEGORIES:
        counts = Counter(value if isinstance(value, (str, int, float, bool)) or value is None else str(value)
                         for value in values)
        named = {bar.get("value") for bar in bars if not bar.get("others")}
        rest = sum(count for value, count in counts.items() if value not in named)
        return [rest if bar.get("others") else counts[bar.get("value")] for bar in bars]
    numbers, counts = sorted(_numbers(values)), []
    for bar, following in zip(bars, [*bars[1:], None]):
        end = bisect_right(numbers, bar["high"]) if following is None \
            else bisect_left(numbers, min(bar["high"], following["low"]))
        counts.append(max(0, end - bisect_left(numbers, bar["low"])))
    return counts
