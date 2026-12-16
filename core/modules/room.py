"""The height each of the two stacks of the dock gets, from what the sections open in them need; no QGIS, no Qt.

Asked on 16/12/2026: the handle goes where the two panels ask for it, neither cut while the other one is half empty.
A position the user gave the handle is not computed here: it wins (ui/layout/dock_chrome.py).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Sequence

LEAST_PART = 0.35  # of the room, for the side that gives way: less is a strip, not a panel


@dataclass(frozen=True)
class Need:
    """What a stack asks for, in pixels, its rail included.

    Attributes:
        wanted: The height that shows the whole of its section.
        least: The height it is never taken under.
        more: What its content can still use beyond ``wanted``: the values a list hides, a chart that draws larger.
        elastic: Its section uses any height (EXPLORING, AGENT, CONFIGURATION).
    """

    wanted: int
    least: int = 0
    more: int = 0
    elastic: bool = False


def upper_height(room: int, upper: Need, lower: Need) -> int:
    """The height of the upper stack; the lower one gets the rest of ``room``.

    Both fit: each has its whole section, and what is left goes to the one that uses any height, else to the widgets
    that can show more, else to both in proportion to their needs. Both do not fit: the section that uses any height
    gives way, down to ``LEAST_PART``; of two that do not, the shorter one is whole when it takes no more than half,
    and the other one scrolls; two long ones scroll alike, each in proportion to its need.
    """
    spare = room - upper.wanted - lower.wanted
    if spare >= 0:
        height = upper.wanted + _upper_part(spare, upper, lower)
    elif upper.elastic != lower.elastic:
        elastic, rigid = (upper, lower) if upper.elastic else (lower, upper)
        kept = max(elastic.least, min(elastic.wanted, round(room * LEAST_PART)))
        given = min(rigid.wanted, room - kept)
        height = room - given if upper.elastic else given
    elif upper.wanted <= room // 2:
        height = upper.wanted
    elif lower.wanted <= room // 2:
        height = room - lower.wanted
    else:
        height = round(room * upper.wanted / (upper.wanted + lower.wanted))
        height = max(round(room * LEAST_PART), min(round(room * (1 - LEAST_PART)), height))
    return max(upper.least, min(room - lower.least, height))


def _upper_part(spare: int, upper: Need, lower: Need) -> int:
    if upper.elastic != lower.elastic:
        return spare if upper.elastic else 0
    used, part = 0, 0
    if not upper.elastic and upper.more + lower.more > 0:
        used = min(spare, upper.more + lower.more)
        part = shares(used, [upper.more, lower.more])[0]
    asked = upper.wanted + lower.wanted
    return part + (round((spare - used) * upper.wanted / asked) if asked else (spare - used) // 2)


def shares(room: int, most: Sequence[int]) -> List[int]:
    """``room`` shared evenly, none given more than its ``most``: what one leaves goes to the others."""
    given = [0] * len(most)
    waiting = sorted((index for index in range(len(most)) if most[index] > 0), key=lambda index: most[index])
    left = max(0, int(room))
    while waiting:
        index = waiting.pop(0)
        given[index] = min(int(most[index]), left // (len(waiting) + 1))
        left -= given[index]
    return given
