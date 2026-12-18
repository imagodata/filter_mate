"""The tabs of the dock: one for each duo of panels; independent of QGIS and Qt.

The dock has an upper and a lower stack. Until 5.1.5 a row of chips listed each of them, and opening a duo took a chip
of either row. One row now lists what is opened together: EXPLORING and FILTERING, then each duo of custom panels, and
each custom panel that goes alone. AGENT stands before them and EXPORTING after them, whatever the number of duos.
"""
from __future__ import annotations

from typing import Collection, Dict, Iterable, List, Mapping, NamedTuple, Optional, Sequence, Tuple

from .duos import AGENT, EXPLORING, FILTERING, NATIVE

EXPORTING, CONFIGURATION = "exporting", "configuration"
ALONE = (EXPORTING, CONFIGURATION)  # they take the dock: nothing above them helps to export or to configure
FIXED = (AGENT,) + ALONE  # the sections whose button never leaves the row


class Tab(NamedTuple):
    key: str  # the section whose chip stands for the tab
    top: str  # the section it opens above, "" for none
    bottom: str  # the one it opens below, "" for none

    def holds(self, key: Optional[str]) -> bool:
        return bool(key) and key in (self.top, self.bottom)


def tabs(top: Iterable[str], bottom: Iterable[str], mates: Mapping[str, str], custom: Collection[str],
         explorers: Collection[str] = ()) -> List[Tab]:
    """The tabs, in their order: the duo of FilterMate, then the custom panels, a duo at the place of its upper panel
    and the panels below that go alone after them.

    Args:
        top: The sections of the upper stack that are in the dock, in their order.
        bottom: Those of the lower stack.
        mates: The duos of custom panels, both ways.
        custom: The custom panels.
        explorers: Those that open with FILTERING, in the place of EXPLORING: it may be below several tabs.
    """
    above, below = list(top), list(bottom)
    found = []
    explores, filters = EXPLORING if EXPLORING in above else "", FILTERING if FILTERING in below else ""
    if explores or filters:
        found.append(Tab(explores or filters, explores, filters))
    paired = set()
    for key in above:
        if key in custom:
            mate = FILTERING if key in explorers else mates.get(key, "")
            mate = mate if mate in below else ""
            paired.add(mate)
            found.append(Tab(key, key, mate))
    found += [Tab(key, "", key) for key in below if key in custom and key not in paired]
    return found


def apart(top: Iterable[str], bottom: Iterable[str], custom: Collection[str]) -> Tuple[List[Tab], List[Tab]]:
    """The tabs above and those below once the two halves are chosen separately (the chain of the splitter is open):
    a tab for each panel of a half, the duo of FilterMate cut in two."""
    return ([Tab(key, key, "") for key in sorted(top, key=lambda key: key != EXPLORING)
             if key == EXPLORING or key in custom],
            [Tab(key, "", key) for key in sorted(bottom, key=lambda key: key != FILTERING)
             if key == FILTERING or key in custom])


def current(listed: Sequence[Tab], top: Optional[str], bottom: Optional[str], last: str = "") -> Optional[Tab]:
    """The tab that is open: the one that holds what the stacks show, both first; the last one opened when two of them
    do, else the one of the upper section."""
    both = next((tab for tab in listed if top and bottom and (tab.top, tab.bottom) == (top, bottom)), None)
    if both is not None:
        return both
    holding = [tab for tab in listed if tab.holds(top) or tab.holds(bottom)]
    if not holding:
        return None
    return next((tab for tab in holding if tab.key == last),
                next((tab for tab in holding if tab.holds(top)), holding[0]))


def halves(tab: Optional[Tab], top: Optional[str], bottom: Optional[str]) -> Tuple[str, str]:
    """The sections whose header the dock shows above and below: the open ones, and the folded half of the tab.
    Nothing comes back beside AGENT, nor beside EXPORTING and CONFIGURATION, which take the dock."""
    above, below = top or "", bottom or ""
    if tab is not None:
        if not above and below not in ALONE:
            above = tab.top
        if not below and above != AGENT:
            below = tab.bottom
    return above, below


def moved(listed: Sequence[Tab], key: str, index: int) -> List[str]:
    """The sections in the order the tabs take once the tab ``key`` is put at ``index`` among the custom ones: the
    panels above, then those below. A panel that goes alone below stays after the duos (``tabs``)."""
    own = [tab for tab in listed if tab.key not in NATIVE]
    chosen = next((tab for tab in own if tab.key == key), None)
    if chosen is None:
        return []
    others = [tab for tab in own if tab.key != key]
    index = max(0, min(index, len(others)))
    order = others[:index] + [chosen] + others[index:]
    return [tab.top for tab in order if tab.top] + [tab.bottom for tab in order
                                                        if tab.bottom and tab.bottom != FILTERING]


def labels(listed: Sequence[Tab], titles: Mapping[str, str], native: str) -> Dict[str, Tuple[str, str]]:
    """``{tab: (name, what it opens)}``: a duo has the name of its upper panel, its tooltip both."""
    named = {}
    for tab in listed:
        if tab.key in NATIVE:
            whole = tab.top and tab.bottom
            named[tab.key] = (native if whole else titles.get(tab.key, tab.key),
                              " + ".join(titles.get(key, key) for key in (tab.top, tab.bottom) if key))
        else:
            named[tab.key] = (titles.get(tab.key, tab.key),
                              " + ".join(titles.get(key, key) for key in (tab.top, tab.bottom) if key))
    return named
