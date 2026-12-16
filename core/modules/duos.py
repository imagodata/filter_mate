"""What the two stacks of the dock show together; independent of QGIS and Qt.

EXPLORING and FILTERING go together, and nothing separates them but a click of the user. A custom panel opens with the
panel it makes a duo with (``model.duos``). Alone, it does without EXPLORING or FILTERING: it holds what it needs, and
EXPLORING above a panel that explores already was the same thing twice (asked on 16/12/2026).
"""
from __future__ import annotations

from typing import Collection, Dict, Mapping, Optional

EXPLORING, FILTERING, AGENT = "exploring", "filtering", "agent"
NATIVE = (EXPLORING, FILTERING)
KEEP = "="  # no section has this key: the other stack stays as it is


def both_ways(pairs: Mapping[str, str]) -> Dict[str, str]:
    """``pairs`` readable from each of its two sides."""
    return {**pairs, **{lower: upper for upper, lower in pairs.items()}}


def beside(key: str, shown: Optional[str], mates: Mapping[str, str], custom: Collection[str],
           present: Collection[str]) -> Optional[str]:
    """What the other stack shows once ``key`` has just opened in its own.

    Args:
        key: The section that opened.
        shown: The section open in the other stack, None with none.
        mates: The duos of the custom panels, both ways.
        custom: The custom panels of the dock.
        present: The sections the other stack can open (neither turned off, nor in a panel of their own).

    Returns:
        The section to open there, None to fold that stack, ``KEEP`` to leave it as it is.
    """
    if key == EXPLORING:
        # EXPORTING and CONFIGURATION stay: they are used with EXPLORING above them.
        return FILTERING if FILTERING in present and (shown is None or shown in custom) else KEEP
    if key == FILTERING:
        return EXPLORING if EXPLORING in present else KEEP
    if key in custom:
        if mates.get(key) in present:
            return mates[key]
        return None if shown in NATIVE else KEEP
    if key != AGENT and shown is None and EXPLORING in present:
        return EXPLORING  # above EXPORTING or CONFIGURATION, as always
    return KEEP
