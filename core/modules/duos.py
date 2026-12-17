"""What the two stacks of the dock show together; independent of QGIS and Qt.

EXPLORING and FILTERING go together, and nothing separates them but a click of the user. A custom panel opens with the
panel it makes a duo with (``model.duos``). Alone, it does without EXPLORING or FILTERING: it holds what it needs, and
EXPLORING above a panel that explores already was the same thing twice (asked on 16/12/2026).

A panel above may open with FILTERING instead (``model.explorers``, asked on 17/12/2026): it stands in the place of
EXPLORING, what is chosen in its widgets is what FILTERING filters from.
"""
from __future__ import annotations

from typing import Collection, Dict, List, Mapping, Optional, Sequence

EXPLORING, FILTERING, AGENT = "exploring", "filtering", "agent"
NATIVE = (EXPLORING, FILTERING)
KEEP = "="  # no section has this key: the other stack stays as it is


def both_ways(pairs: Mapping[str, str]) -> Dict[str, str]:
    """``pairs`` readable from each of its two sides."""
    return {**pairs, **{lower: upper for upper, lower in pairs.items()}}


def beside(key: str, shown: Optional[str], mates: Mapping[str, str], custom: Collection[str],
           present: Collection[str], alone: Collection[str] = (), explorers: Collection[str] = ()) -> Optional[str]:
    """What the other stack shows once ``key`` has just opened in its own.

    Args:
        key: The section that opened.
        shown: The section open in the other stack, None with none.
        mates: The duos of the custom panels, both ways.
        custom: The custom panels of the dock.
        present: The sections the other stack can open (neither turned off, nor in a panel of their own).
        alone: The sections that take the dock (EXPORTING and CONFIGURATION, with one tab for each duo).
        explorers: The custom panels that open with FILTERING, in the place of EXPLORING.

    Returns:
        The section to open there, None to fold that stack, ``KEEP`` to leave it as it is.
    """
    if key in alone:
        return None
    if key == EXPLORING:
        # EXPORTING and CONFIGURATION stay: they are used with EXPLORING above them, unless they take the dock.
        return FILTERING if FILTERING in present and (shown is None or shown in custom or shown in alone) else KEEP
    if key == FILTERING:
        return EXPLORING if EXPLORING in present and shown not in explorers else KEEP
    if key in explorers and FILTERING in present:
        return FILTERING
    if key in custom:
        if mates.get(key) in present:
            return mates[key]
        return None if shown in NATIVE or shown in alone else KEEP
    if key != AGENT and shown is None and EXPLORING in present:
        return EXPLORING  # above EXPORTING or CONFIGURATION, as always
    return KEEP


# --- the steps of a duo as one history ------------------------------------------------------------------------------

Steps = Mapping[str, int]  # {panel: the number of an operation}; numbers grow with time, whatever the panel
Groups = Sequence[Steps]  # the operations one click made in both panels


def _with_its_group(first: str, steps: Steps, groups: Groups) -> List[str]:
    """``first`` and the panels whose operation was made by the same click."""
    group = next((group for group in groups if group.get(first) == steps[first]), {})
    return [name for name in steps if name == first or group.get(name) == steps[name]]


def undone(last: Steps, groups: Groups) -> List[str]:
    """The panels Undo takes a step in, in that order: the newest operation, with the one of the same click.

    Args:
        last: The last operation of each panel that has one.
    """
    if not last:
        return []
    return sorted(_with_its_group(max(last, key=last.__getitem__), last, groups), key=last.__getitem__, reverse=True)


def redone(following: Steps, last: Steps, groups: Groups) -> List[str]:
    """The panels Redo takes a step in, in that order: the first operation undone, with the one of the same click.

    An operation made in one panel since the other one was undone leaves nothing to redo there, as in a single
    history: its layers are no longer those it changed.

    Args:
        following: The operation each panel would redo.
        last: The last operation of each panel that has one.
    """
    newest = max(last.values(), default=0)
    ahead = {name: step for name, step in following.items() if step > newest}
    if not ahead:
        return []
    return sorted(_with_its_group(min(ahead, key=ahead.__getitem__), ahead, groups), key=ahead.__getitem__)


def clicks(stacks: Mapping[str, Sequence[int]], groups: Groups, redo: bool, newest: int = 0) -> int:
    """How many times Undo (``redo``: Redo) can be clicked: the operations of one click count once.

    Args:
        stacks: The operations of each panel, the one taken first last.
        newest: The newest operation still applied (``redo``): one undone before it is not taken (``redone``).
    """
    left = {name: list(stack) for name, stack in stacks.items() if stack and (stack[-1] > newest or not redo)}
    count = 0
    while any(left.values()):
        tops = {name: stack[-1] for name, stack in left.items() if stack}
        taken = redone(tops, {}, groups) if redo else undone(tops, groups)
        for name in taken:
            left[name].pop()
        count += 1
    return count
