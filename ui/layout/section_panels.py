# -*- coding: utf-8 -*-
"""The sections of the dock in panels of QGIS: separated, grouped, merged.

* Every section can leave the dock for a panel of QGIS, which is dragged, tabbed with the panels of QGIS or
  floated as the user likes. The last section of the dock stays in it: the dock is never left empty.
* EXPLORING leaves by its own menu entry, or dragged: "every section out" keeps it in the dock, which is then its
  panel. Its panel goes above the dock the first time: what it selects stays over FILTERING, which works on it.
  Away from FILTERING it shows a chooser of the current layer of its own (ui/widgets/layer_chooser_mirror.py).
* A panel holds one section or several. With several, it lists them in a rail as the dock does
  (ui/widgets/section_rail.py): one is open, its chips are dragged to put them in another order.
* Two panels of FilterMate put together merge: a panel dropped as a tab of another one gives it its sections, and
  dropped as a tab of the dock it gives them back to the dock. They are never two tabs side by side.
* A chip is dragged from a rail to another: onto a panel, its section joins it; onto the rail of its stack in the
  dock, it comes back; out of every panel, it gets a new one where it was dropped.
* Taken out without saying where, a section joins the panel that already holds sections of its stack (FILTERING,
  EXPORTING and CONFIGURATION go together, as in the dock), else it gets a new panel: below the dock when the dock
  can spare the height, beside it otherwise. Afterwards QGIS puts each panel back where the user left it (it
  knows a panel by its object name, that of its first section).
* Every section taken out at once (the menu, « Separate panels »), AGENT has its own panel, or is a tab of the panel of
  FILTERING where the column is too short for three panels one under the other (``stack_fits``).
* The widgets are those of the dock, moved: everything wired to them keeps working, nothing is kept in step. The
  page of a section keeps its place in the tool box, so the indexes the code relies on do not move.
* A section in a panel takes its buttons with it (ui/layout/section_bars.py), and they act whatever is open in the
  dock. Closing a panel brings its sections back to the dock, folded.
* What is apart, and with what, is kept in ``FilterMate/panels/detached`` (``agent,filtering+exporting``) and
  restored when the dock is built.
* Custom panels can go to the panels window instead (ui/layout/panels_window.py): side by side in a window of their
  own, for another screen. They leave the dock and come back the same way, the window is one more place a section
  is apart in (``_home``), and never a panel of QGIS: a section is in one or the other. What the window holds is kept
  with the layout of the project, as the custom panels apart (``window_state``, ``restore_window``).
* A change of what the dock or a panel shows (a section out, back, in another panel, another one opened, the panel
  moved) sizes it again in its column of the window (``column_heights``), with the column it left: FILTERING and
  EXPORTING, their rows at their own height, at the height they need; the room left to EXPLORING, AGENT and
  CONFIGURATION, else to the other panels of QGIS there; a column too narrow for the rows made wider. A setting
  that changes them all (a section turned on or off, the height of the rows, the buttons, the profile) sizes every
  column. Not a separator dragged, a click on what is open already, a mouse button held down, nor QGIS starting: the
  sizes the user and QGIS set stay until such a change (``APP.DOCKWIDGET.PANEL_SIZING`` = ``manual``: always).
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .section_registry import FieldView, KeysView, REGISTRY, Section  # noqa: F401 - shared with section owners

logger = logging.getLogger("FilterMate")

DETACHABLE = KeysView()
BOTTOM = KeysView("bottom")  # the sections of the lower stack: they go together


def scrolls(key: str) -> bool:
    """A section scrolls in a panel of its own as it does in the dock: those of the lower stack (the tool box gave
    them a scroll area), and a custom panel wherever it comes from. EXPLORING and AGENT scroll inside themselves."""
    section = REGISTRY.get(key)
    return key in BOTTOM or bool(section is not None and section.custom)


STAYS = "exploring"  # the section "every section out" leaves in the dock, and the first to come back to an empty one
TITLES = FieldView("title")
SETTINGS_KEY = "FilterMate/panels/detached"
BESIDE_KEY = "FilterMate/panels/agent_beside"  # AGENT stands beside the dock for want of height (_agent_beside)
DOCK_AREA_KEY = "FilterMate/panels/dock_area"  # the area the dock was given the last time (DOCK_POSITION)
PANEL_NAME = "FilterMatePanel_{}"  # the object name of a panel: QGIS saves and restores its place under it
PANEL_MENU_NAME = "mPanelMenu"  # the menu View > Panels of QGIS
CONTENTS_NAME = "dockWidgetContents"  # the rules of the style sheets of the dock all start from this name
PANEL_MARGIN = 2  # as the contents of the dock
FUSION_SETTLE_MS = 400  # a dock dropped with the mouse is plugged at the end of an animation (about 200 ms)
PANEL_GAP = 8  # between the rail of a panel and its open section, as in the dock
Groups = Tuple[Tuple[str, ...], ...]


def parse_groups(value: Any) -> Groups:
    """The panels kept in the settings, each with its sections in their order: ``agent,filtering+exporting``. Known
    sections only, once each. A list holds one panel per item: its sections, or its text (``filtering+exporting``;
    a name alone is a panel of its own)."""
    if isinstance(value, str):
        names = [part.split("+") for part in value.split(",")]
    elif isinstance(value, (Sequence, set, frozenset)):
        names = [list(part) if isinstance(part, Sequence) and not isinstance(part, str) else str(part).split("+") for part in value]
    else:
        return ()
    seen: set = set()
    groups: List[Tuple[str, ...]] = []
    for part in names:
        members = []
        for name in part:
            key = str(name).strip().lower()
            if key in DETACHABLE and key not in seen:
                seen.add(key)
                members.append(key)
        if members:
            groups.append(tuple(members))
    return tuple(groups)


def format_groups(groups: Iterable[Any]) -> str:
    return ",".join("+".join(group) for group in parse_groups(list(groups)))


def parse_detached(value: Any) -> Tuple[str, ...]:
    """The sections apart, whatever their panel, in the order of the dock."""
    apart = {key for group in parse_groups(value) for key in group}
    return tuple(key for key in DETACHABLE if key in apart)


def persistent(groups: Iterable[Sequence[str]]) -> List[Tuple[str, ...]]:
    """The panels ``groups`` with their sections of FilterMate only: a custom panel goes with its project."""
    kept = [tuple(key for key in group if not REGISTRY.get(key).custom) for group in parse_groups(list(groups))]
    return [group for group in kept if group]


def remembered(groups: Iterable[Sequence[str]], saved: Iterable[Sequence[str]], present: Iterable[str],
               custom: bool = False) -> Groups:
    """What is kept: the panels as they are now, and each section ``saved`` as apart that the dock does not hold
    this time (AGENT turned off, or not installed yet, is not among those ``present``): it is apart again the day
    it comes back. It is kept with the sections it shared a panel with, at its place among them, when one of them
    is still in a panel; in a panel of its own otherwise. ``custom``: for a project, whose custom panels are kept too;
    the profile has none."""
    now = [list(group) for group in (parse_groups(list(groups)) if custom else persistent(groups))]
    apart = {key for group in now for key in group}
    here = set(present)
    alone: List[Tuple[str, ...]] = []
    for group in persistent(saved):
        for position, key in enumerate(group):
            if key in apart or key in here:
                continue  # in a panel, or in the dock where the user put it back
            mates = [mate for mate in group if mate != key and mate in apart]
            host = next((panel for panel in now if mates and mates[0] in panel), None)
            if host is None:
                alone.append((key,))
                continue
            after = [mate for mate in group[position + 1:] if mate in host]
            host.insert(host.index(after[0]) if after else len(host), key)
            apart.add(key)
    return tuple(tuple(group) for group in now) + tuple(alone)


def with_moved(saved: Iterable[Sequence[str]], now: Iterable[Sequence[str]], moved: Iterable[str]) -> Groups:
    """What the profile keeps once the sections of FilterMate ``moved`` in a project are where they are ``now``: they
    follow, the others stay as they are ``saved``, whatever the panels of that project. One that is apart shares the
    panel of the first section of its own that the profile keeps apart, at its place among them; without any, it has
    its own."""
    follow = set(moved)
    kept = [[key for key in group if key not in follow] for group in persistent(saved)]
    for group in persistent(now):
        for position, key in enumerate(group):
            if key not in follow:
                continue
            host = next((panel for mate in group for panel in kept if mate in panel), None)
            if host is None:
                kept.append([key])
                continue
            after = [mate for mate in group[position + 1:] if mate in host]
            host.insert(host.index(after[0]) if after else len(host), key)
    return tuple(tuple(group) for group in kept if group)


def with_order(saved: Iterable[Sequence[str]], order: Iterable[str]) -> Groups:
    """``saved`` once the chips of a panel were dragged into ``order``: its sections change places among themselves in
    the panels that the profile keeps them in."""
    dragged = list(order)
    kept = []
    for group in persistent(saved):
        line = iter([key for key in dragged if key in group])
        kept.append(tuple(next(line) if key in dragged else key for key in group))
    return tuple(kept)


def can_leave(key: str, in_dock: Iterable[str]) -> bool:
    """``key`` may leave the dock: it is in it, and not alone there (the last section of the dock stays)."""
    here = list(in_dock)
    return key in here and len(here) > 1


def would_leave(in_dock: Iterable[str]) -> List[str]:
    """What "every section out" moves, among the sections ``in_dock``: all of them but EXPLORING, whose panel the
    dock then is; with EXPLORING already apart, all but the last one, which stays in the dock."""
    here = [key for key in DETACHABLE if key in set(in_dock)]
    return [key for key in here if key != STAYS] if STAYS in here else here[:-1]


def comes_back(detached: Iterable[str]) -> Optional[str]:
    """The section that comes back to a dock left with none: EXPLORING when it is apart, else the first one."""
    apart = [key for key in DETACHABLE if key in set(detached)]
    if STAYS in apart:
        return STAYS
    return apart[0] if apart else None


def smart_group(key: str, groups: Iterable[Sequence[str]]) -> Optional[str]:
    """The panel a section joins when it is taken out without saying where: the one that already holds a section
    of its stack (FILTERING, EXPORTING and CONFIGURATION go together, as in the dock), named by its first section.
    None: a new panel (AGENT, EXPLORING, or the first section of the lower stack to leave)."""
    if key not in BOTTOM:
        return None
    for group in groups:
        if key not in group and any(member in BOTTOM for member in group):
            return group[0]
    return None


def panel_title(members: Sequence[str]) -> str:
    return " · ".join(TITLES[key] for key in members if key in TITLES)


PANEL_MIN_HEIGHT = 180
EXPLORING_SHARE = 0.45  # of the room the dock had, for EXPLORING placed above it the first time
PANEL_MAX_SHARE = 0.55  # of the room the dock had: it keeps EXPLORING, which needs the larger part
TITLE_ROOM = 30  # the title bar of the panel, above its contents
# What a panel needs, its title included, to show more than its title: the chooser of EXPLORING whole, the rows of
# FILTERING, a request of AGENT with its answer (``stack_fits``).
DOCK_ROOM, ROWS_ROOM, AGENT_ROOM = 320, 480, 300
STARTUP_SETTLE_MS = 1500  # after the panels of the last time are restored, before any pass (SectionPanels.hold)
PRESS_FORGET_MS = 10000  # a press on a dock whose release never came is forgotten after this
_UNSEEN = object()  # what a panel showed open before it was ever looked at
FLOATING_SIZE = (360, 460)  # a panel made by a chip dropped out of every panel


def panel_height(hint: int, room: int, spare: int) -> int:
    """The height a panel gets when it is put below the dock for the first time, out of the ``room`` the dock had:
    what its section asks (``hint``), no less than a few rows, no more than its share nor than what the dock can
    ``spare`` above its own minimum. 0 when the dock has not that much to give: a sliver below it would be of no
    use, the panel goes beside the dock instead."""
    if spare < PANEL_MIN_HEIGHT:
        return 0
    return int(max(PANEL_MIN_HEIGHT, min(hint, room * PANEL_MAX_SHARE, spare)))


def stack_fits(room: int, needs: Iterable[int]) -> bool:
    """Whether panels one under the other in a column of ``room`` pixels each get what they need (``needs``). On a
    screen of 1 000 pixels three of them did not: EXPLORING was left 170, its title and nothing else (audit of
    23/12/2026, A7); AGENT is then a tab of the panel of FILTERING instead of a third panel."""
    return room >= sum(needs)


PANEL_SIZING_AUTO, PANEL_SIZING_MANUAL = "auto", "manual"  # APP.DOCKWIDGET.PANEL_SIZING
RIGID, ELASTIC, OTHER = "rigid", "elastic", "other"  # what a dock of a column does with more height (column_heights)


def panel_sizing(config_data: Any) -> str:
    """``APP.DOCKWIDGET.PANEL_SIZING``: ``manual`` when it says so, ``auto`` otherwise (the default, and a
    configuration written before the setting, which has none)."""
    try:
        node = config_data["APP"]["DOCKWIDGET"]["PANEL_SIZING"]
    except (KeyError, TypeError):
        return PANEL_SIZING_AUTO
    value = node.get("value") if isinstance(node, dict) else node
    manual = isinstance(value, str) and value.strip().lower() == PANEL_SIZING_MANUAL
    return PANEL_SIZING_MANUAL if manual else PANEL_SIZING_AUTO


def _spread(amount: int, weights: Sequence[float], minimums: Sequence[int]) -> List[int]:
    """``amount`` shared in proportion to ``weights``, none below its minimum (those that would be are held to it
    and the others share what is left); whole pixels that add up to ``amount``. The minimums alone when they ask
    for more than ``amount``."""
    count = len(weights)
    if amount <= sum(minimums):
        return list(minimums)
    shares: List[float] = [0.0] * count
    free = list(range(count))
    left = float(amount)
    while free:
        total = sum(weights[i] for i in free)
        held = [i for i in free if (left * weights[i] / total if total > 0 else left / len(free)) < minimums[i]]
        if not held:
            for i in free:
                shares[i] = left * weights[i] / total if total > 0 else left / len(free)
            break
        for i in held:
            shares[i] = minimums[i]
            left -= minimums[i]
        free = [i for i in free if i not in held]
    heights = [int(share) for share in shares]
    for i in sorted(range(count), key=lambda i: heights[i] - shares[i])[:amount - sum(heights)]:
        heights[i] += 1  # the pixels lost to rounding, to those that lost the most
    return heights


def column_heights(docks: Sequence[Tuple[str, int, int, int]], room: int) -> List[int]:
    """The heights of the docks of a column of the window of QGIS, top to bottom, that share ``room``. Each dock is
    ``(kind, minimum, need, weight)``:

    * ``RIGID``: a panel of FilterMate that has nothing to do with more height than it ``need``s (FILTERING or
      EXPORTING, their rows at their own height): it gets that height.
    * ``ELASTIC``: a panel of FilterMate that uses any height (EXPLORING, AGENT, CONFIGURATION): what the rigid ones
      leave goes to these, in proportion to their ``weight`` (the height they have: the share the user, or the first
      place of the panel, left them).
    * ``OTHER``: a panel of QGIS (Layers, Browser...), or a group of tabs: it keeps its height (its ``weight``) when
      an elastic one takes the rest; it takes it, the others of its kind in proportion to their heights, otherwise.

    Rigid panels alone in their column share it in proportion to their need: nothing else can take the room. None
    is given less than its ``minimum``; when the room is short, the elastic ones give up height down to theirs
    first, then the panels of QGIS, the rigid ones last (their rows would be cut)."""
    count = len(docks)
    kinds = [dock[0] for dock in docks]
    minimums = [max(0, int(dock[1])) for dock in docks]
    wanted = [max(minimums[i], int(docks[i][2])) if kinds[i] == RIGID else 0 for i in range(count)]
    elastic = [i for i in range(count) if kinds[i] == ELASTIC]
    others = [i for i in range(count) if kinds[i] == OTHER]
    rigid = [i for i in range(count) if kinds[i] == RIGID]
    heights = [0] * count
    if not elastic and not others:
        for i, height in zip(rigid, _spread(room, [wanted[i] for i in rigid], [minimums[i] for i in rigid])):
            heights[i] = height
        return heights
    if elastic:
        receivers, weights, kept = elastic, [float(docks[i][3] or 0) for i in elastic], rigid + others
        for i in others:
            wanted[i] = max(minimums[i], int(docks[i][3] or 0))
    else:
        receivers, weights, kept = others, [float(docks[i][3] or 0) for i in others], rigid
    floor = sum(minimums[i] for i in receivers)
    held = room - floor  # what the rigid ones and the panels kept can have at most
    if sum(wanted[i] for i in kept) <= held:
        for i in kept:
            heights[i] = wanted[i]
    else:  # short: the panels of QGIS give up height first, down to their minimum; the rigid ones last
        yielding = [i for i in kept if kinds[i] == OTHER]
        rows = [i for i in kept if kinds[i] == RIGID]
        others_room = max(sum(minimums[i] for i in yielding), held - sum(wanted[i] for i in rows))
        for i, height in zip(yielding, _spread(others_room, [wanted[i] for i in yielding],
                                               [minimums[i] for i in yielding])):
            heights[i] = height
        rows_room = max(0, held - sum(heights[i] for i in yielding))
        if sum(wanted[i] for i in rows) <= rows_room:
            for i in rows:
                heights[i] = wanted[i]
        else:
            for i, height in zip(rows, _spread(rows_room, [wanted[i] for i in rows], [minimums[i] for i in rows])):
                heights[i] = height
    rest = room - sum(heights[i] for i in kept)
    for i, height in zip(receivers, _spread(rest, weights, [minimums[i] for i in receivers])):
        heights[i] = height
    return heights


def column_of(index: int, rects: Sequence[Tuple[int, int, int, int]]) -> List[int]:
    """The docks stacked with ``rects[index]`` in one column of a dock area, top to bottom. ``rects``: ``(left, top,
    width, height)`` of the docks of the area. In the column: those whose width overlaps its own over more than half
    of the narrower one; of two side by side, the one that overlaps it more (a dock beside it is in another column,
    and a dock across both columns is in each)."""
    left, _top, width, _height = rects[index]
    found = []
    for other, (x, _y, w, _h) in enumerate(rects):
        overlap = min(x + w, left + width) - max(x, left)
        if 2 * overlap > min(w, width):
            found.append((other, overlap))
    kept: List[int] = []
    for other, _overlap in sorted(found, key=lambda item: (-item[1], item[0] != index)):
        y, h = rects[other][1], rects[other][3]
        if all(min(y + h, rects[mate][1] + rects[mate][3]) - max(y, rects[mate][1]) <= 0 for mate in kept):
            kept.append(other)
    return sorted(kept, key=lambda other: rects[other][1])


def floating_height(kind: str, minimum: int, need: int, current: int, hint: int, fresh: bool, available: int) -> int:
    """The height of a floating panel: what its section needs when it is rigid; elastic, the height it has when it
    was elastic already (the user may have sized it), else a comfortable one, no less than ``FLOATING_SIZE`` and what
    its contents ask for (``hint``). No less than its minimum, and never more than the screen has (``available``),
    the minimum included; with no screen known (0), no more than it has or ``FLOATING_SIZE`` (what its rows need,
    rigid)."""
    if kind == RIGID:
        height = need
    elif fresh:
        height = max(current, FLOATING_SIZE[1], hint)
    else:
        height = current
    limit = available if available > 0 else max(current, FLOATING_SIZE[1], need if kind == RIGID else 0)
    return max(0, min(max(minimum, height), limit))


def floating_corner(corner: Tuple[int, int], size: Tuple[int, int], area: Tuple[int, int, int, int]) -> Tuple[int, int]:
    """The top left corner of a floating panel of ``size`` asked at ``corner``, brought back so that the panel is
    whole in ``area`` (left, top, right, bottom of the screen); its left and top first when it is larger than it."""
    left = max(area[0], min(corner[0], area[2] - size[0] + 1))
    top = max(area[1], min(corner[1], area[3] - size[1] + 1))
    return left, top


def window_candidates(custom: Iterable[str], in_dock: Iterable[str], windowed: Iterable[str]) -> List[str]:
    """What "every panel in the panels window" moves, in the order of ``custom`` (the custom panels the dock has):
    each one not in the window yet. One in a panel of its own goes; one in the dock goes while the dock keeps
    another section (``in_dock``: the sections it shows; the dock is never left empty)."""
    here, inside = list(in_dock), set(windowed)
    taken: List[str] = []
    for key in custom:
        if key in inside:
            continue
        if key in here:
            if len(here) < 2:
                continue
            here.remove(key)
        taken.append(key)
    return taken


def menu_entries(key: str, groups: Iterable[Sequence[str]],
                 present: Iterable[str] = DETACHABLE, windowed: Iterable[str] = ()) -> List[Tuple[str, str]]:
    """What the menu of the section ``key`` offers, as ``(command, name)``, to separate, group and merge:

    * ``detach``: its own panel (from the dock, where the last section stays, or out of a panel it shares);
    * ``group``: into another panel, named by its first section; the one ``smart_group`` gives comes first, before
      ``detach`` for a section of the dock: it is where the section goes when nothing says where;
    * ``window``: a custom panel into the panels window (ui/layout/panels_window.py), from the dock or from a panel;
    * ``attach``: merged back into the dock;
    * ``detach_all`` when it would take another section than this one out of the dock (EXPLORING is not one of
      them: the dock is then its panel), ``window_all`` when every panel in the panels window would move another
      custom panel than this one (``window_candidates``), ``attach_all`` when a section is apart.

    A panel in the panels window is offered a panel of its own, the other panels, and the dock (``attach``).

    ``present``: the sections the dock has, in it or apart (a section turned off is not among them); ``windowed``:
    the panels in the panels window."""
    panels = parse_groups([list(group) for group in groups])
    shown = set(present)
    inside = [name for name in windowed if name in shown]
    home = next((group for group in panels if key in group), None)
    apart = [name for group in panels for name in group]
    in_dock = [name for name in DETACHABLE if name in shown and name not in apart and name not in inside]
    others = [group[0] for group in panels if group is not home]
    smart = smart_group(key, panels)
    join = [("group", anchor) for anchor in ([smart] if smart in others else []) + [a for a in others if a != smart]]
    section = REGISTRY.get(key)
    custom = section is not None and section.custom
    entries: List[Tuple[str, str]] = []
    if key in inside:
        entries += [("detach", key)] + join + [("attach", key)]
    elif home is None:
        if can_leave(key, in_dock):
            first = join[:1] if smart in others else []
            entries += first + [("detach", key)] + join[len(first):]
            if custom:
                entries.append(("window", key))
    else:
        if len(home) > 1:
            entries.append(("detach", key))
        entries += join
        if custom:
            entries.append(("window", key))
        entries.append(("attach", key))
    if [name for name in would_leave(in_dock) if name != key]:
        entries.append(("detach_all", ""))
    mates = [name for name in DETACHABLE if name in shown and REGISTRY.get(name) is not None and REGISTRY.get(name).custom]
    if custom and [name for name in window_candidates(mates, in_dock, inside) if name != key]:
        entries.append(("window_all", ""))
    if apart or inside:
        entries.append(("attach_all", ""))
    # « Move to the top / bottom » is « Role ▸ » since lot 3 of the proposal of 21/12/2026 (ui/controllers/role_menu.py,
    # added by ``SectionPanels.build_menu``); a chip dragged to the other rail still changes the stack of its panel.
    return entries


def fusion(order: Sequence[Any], tabbed: Sequence[Sequence[Any]], with_dock: Sequence[Any],
           mover: Any = None) -> Optional[Tuple[Any, Any]]:
    """Two panels of FilterMate put together merge. ``order``: the panels, the oldest first; ``tabbed``: for each
    one, the panels it is tabbed with; ``with_dock``: those tabbed with the dock. ``(source, target)`` of the first
    merge to do, target None for the dock; None when nothing is tabbed. The panel that was moved (``mover``) gives
    its sections to the one that was there, else the newer to the older."""
    for panel in order:
        if panel in with_dock:
            return panel, None
    for panel, mates in zip(order, tabbed):
        for other in mates:
            if other is panel or other not in order:
                continue
            newer = panel if order.index(panel) > order.index(other) else other
            source = mover if mover in (panel, other) else newer
            return source, (other if source is panel else panel)
    return None


def restore_dock_first(detached: Iterable[Any], saved_area: Any, area: Any) -> bool:
    """The dock goes back where QGIS remembers it, rather than at the end of the ``area`` of its setting, when
    sections were in panels the last time: QGIS keeps their places relative to it, and added again after them the
    dock came back below the panel that was under it. A change of ``DOCK_POSITION`` since wins: the dock goes to
    its new area (``saved_area`` is the one it was given the last time)."""
    return bool(tuple(detached)) and saved_area is not None and str(saved_area) == str(area)


def _tr(text: str) -> str:
    from qgis.PyQt.QtCore import QCoreApplication
    return QCoreApplication.translate("SectionPanels", text)


def _area_number(area: Any) -> int:
    """A Qt.DockWidgetArea as a number, in Qt5 (an int) and in Qt6 (an enum)."""
    return int(getattr(area, "value", area))


def _mouse_down() -> bool:
    """A button of the mouse is down: a dock, a panel or a chip may be dragged (Qt 5 gives an int, Qt 6 a flag)."""
    from qgis.PyQt.QtWidgets import QApplication
    buttons = QApplication.mouseButtons()
    return int(getattr(buttons, "value", buttons)) != 0


def _scroll_area_class() -> Any:
    from qgis.PyQt.QtWidgets import QScrollArea
    return QScrollArea


def _list_panel(window: Any, dock: Any) -> None:
    """``dock`` in the menu of the panels of QGIS, where ``iface.addDockWidget`` puts the docks it adds."""
    try:
        from qgis.PyQt.QtWidgets import QMenu
        menu = window.findChild(QMenu, PANEL_MENU_NAME)
        action = dock.toggleViewAction()
        if menu is not None and action not in menu.actions():
            menu.addAction(action)
    except Exception:  # nosec B110 - the panel is there, only not listed in the menu
        pass


def place_dock(dock: Any, iface: Any, area: Any) -> bool:
    """``dock`` in the main window of QGIS: where QGIS remembers it when sections were in panels the last time
    (``restore_dock_first``), else in ``area`` as ever. True when its place was restored."""
    restored = False
    panels = getattr(dock, "_fm_panels", None)
    if panels is not None:
        panels.hold()  # placed, then the panels restored: no size of QGIS is changed meanwhile
    try:
        from qgis.PyQt.QtCore import QSettings
        settings = QSettings()
        number = _area_number(area)
        if restore_dock_first(_saved(), settings.value(DOCK_AREA_KEY), number):
            window = iface.mainWindow()
            restored = bool(window.restoreDockWidget(dock))
            if restored:
                _list_panel(window, dock)
        settings.setValue(DOCK_AREA_KEY, number)
    except Exception:
        logger.debug("The place of the dock was not restored", exc_info=True)
    if not restored:
        iface.addDockWidget(area, dock)
    return restored


def _saved() -> Groups:
    try:
        from qgis.PyQt.QtCore import QSettings
        return parse_groups(QSettings().value(SETTINGS_KEY, ""))
    except Exception:
        return ()


def _layout_moved(dock: Any) -> None:
    """Where the sections are changed: the name of the layout follows (Classic, Hybrid, Separate panels, or
    custom: ui/layout/layout_preset.py)."""
    try:
        from .layout_preset import refresh_soon
        refresh_soon(dock)
    except Exception:
        logger.debug("Layout not named after a move", exc_info=True)


def _save(groups: Iterable[Sequence[str]]) -> None:
    try:
        from qgis.PyQt.QtCore import QSettings
        QSettings().setValue(SETTINGS_KEY, format_groups(groups))
    except Exception:  # nosec B110 - a convenience: the sections come back in the dock next time
        pass


def _agent_beside(value: Optional[bool] = None) -> bool:
    """Whether the place of AGENT beside the dock is the one FilterMate gave it for want of height, not one the user
    chose. QGIS keeps that place and puts AGENT back there each time it leaves the dock, in the next sessions too: so
    this is kept as well, until AGENT is put elsewhere. ``value``: what it is from now on."""
    try:
        from qgis.PyQt.QtCore import QSettings
        settings = QSettings()
        if value is None:
            return bool(settings.value(BESIDE_KEY, False, type=bool))
        if value:
            settings.setValue(BESIDE_KEY, True)
        else:
            settings.remove(BESIDE_KEY)
        return value
    except Exception:  # nosec B110 - AGENT stays where it is
        return False


def _panel_class():
    """A QGIS dock that holds sections, lists them in a rail when they are several, and says when the user closes
    it or drops the chip of a section on it."""
    from qgis.PyQt.QtCore import pyqtSignal
    from qgis.PyQt.QtWidgets import QFrame, QScrollArea, QVBoxLayout, QWidget
    from ..widgets.section_rail import SECTION_MIME, TAKES_SECTIONS, make_rail
    try:
        from qgis.gui import QgsDockWidget as Base
    except ImportError:
        from qgis.PyQt.QtWidgets import QDockWidget as Base

    class SectionPanel(Base):
        closed_by_user = pyqtSignal(object)  # this panel
        section_dropped = pyqtSignal(str, object)  # the chip of a section dropped on this panel, out of its rail
        opened = pyqtSignal(object)  # this panel: another of its sections is open (whoever opened it)

        def __init__(self, parent: Any, accepts: Any, dark: Any, icons: Any = None) -> None:
            super().__init__("", parent)
            self.members: List[str] = []
            self._accepts = accepts
            self._boxes: Dict[str, Any] = {}
            self._pages: Dict[str, Any] = {}
            self._current: Optional[str] = None
            # The section QGIS keeps the place of the panel under, while it is not here yet (AGENT comes after the
            # others when the dock opens): named after the sections it has, the panel would get another place.
            self.kept_name: Optional[str] = None
            self.setProperty(TAKES_SECTIONS, True)  # it decides itself what a dragged chip does on it
            holder = QWidget(self)
            holder.setObjectName(CONTENTS_NAME)
            self.body = QVBoxLayout(holder)
            self.body.setContentsMargins(PANEL_MARGIN, PANEL_MARGIN, PANEL_MARGIN, PANEL_MARGIN)
            self.body.setSpacing(PANEL_GAP)
            self.rail = make_rail(holder, accepts=lambda key: accepts(key, self), dark=dark, icons=icons)
            self.body.addWidget(self.rail)
            self.rail.hide()  # one section: the title of the panel names it
            self.by_user = False  # the section being opened was chosen in the rail (``_chosen``)
            self.rail.chosen.connect(self._chosen)
            self.setWidget(holder)
            self.setAcceptDrops(True)

        # --- its sections -------------------------------------------------------------

        def add(self, key: str, page: Any, scrollable: bool, index: Optional[int] = None) -> None:
            """``page`` as the section ``key`` of the panel, at ``index`` of its rail (last without one); it is the
            open one: the section that just came is the one looked at."""
            box = QWidget(self.widget())
            box.setObjectName("widget_section_box")
            column = QVBoxLayout(box)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(0)
            if scrollable:  # as in the tool box: the section scrolls when the panel is shorter than it
                scroll = QScrollArea(box)
                scroll.setObjectName("scrollArea_section_panel")
                scroll.setWidgetResizable(True)
                scroll.setFrameShape(QFrame.Shape.NoFrame)
                scroll.setWidget(page)
                column.addWidget(scroll, 1)
            else:
                column.addWidget(page, 1)
            page.show()
            self.body.addWidget(box, 1)
            self._boxes[key] = box
            self._pages[key] = page
            members = [name for name in self.members if name != key]
            at = len(members) if index is None else max(0, min(index, len(members)))
            self.members = members[:at] + [key] + members[at:]
            self.rail.set_sections(self.members)
            self.open(key)

        def take(self, key: str) -> Any:
            """The page of ``key``, out of the panel (the bar of its buttons left before); None when it is not here."""
            page = self._pages.pop(key, None)
            box = self._boxes.pop(key, None)
            if page is None or box is None:
                return None
            viewport = page.parentWidget()
            area = viewport.parentWidget() if viewport is not None else None
            if isinstance(area, QScrollArea) and area.widget() is page and box.isAncestorOf(area):
                area.takeWidget()
            elif box.isAncestorOf(page):  # not a page that was already put elsewhere (a move that failed half way)
                box.layout().removeWidget(page)
                page.setParent(None)
            self.body.removeWidget(box)
            box.setParent(None)
            box.deleteLater()
            self.members = [name for name in self.members if name != key]
            self.rail.set_sections(self.members)
            if self._current == key:
                self._current = None
                if self.members:
                    self.open(self.members[0])
            else:
                self.open(self._current)
            return page

        def _chosen(self, key: str) -> None:
            """A click on a chip of the rail. ``by_user`` says so to who hears ``opened``: the agent and the scripts
            open a section here too, and what they open does not take the dock from AGENT."""
            self.by_user = True
            try:
                self.open(key)
            finally:
                self.by_user = False

        def open(self, key: Optional[str]) -> None:
            """The section ``key`` shown, the others folded; the rail is there with several sections."""
            if key not in self._boxes:
                key = self.members[0] if self.members else None
            changed = key != self._current
            self._current = key
            for name, box in self._boxes.items():
                box.setVisible(name == key)
            self.rail.set_current(key)
            self.rail.setVisible(len(self.members) > 1 or any(
                REGISTRY.get(name) is not None and REGISTRY.get(name).custom for name in self.members))
            if changed:
                self.opened.emit(self)

        def current(self) -> Optional[str]:
            return self._current

        def page(self, key: str) -> Any:
            return self._pages.get(key)

        def box_layout(self, key: str) -> Any:
            """The column of ``key``: its page, then the bar of its buttons."""
            box = self._boxes.get(key)
            return box.layout() if box is not None else None

        def set_order(self, order: Sequence[str]) -> None:
            self.members = [key for key in order if key in self._boxes] + [
                key for key in self.members if key not in order]

        def retitle(self) -> None:
            """Named after its sections; QGIS keeps its place under the name of the first one (``kept_name`` until
            that section is here)."""
            if not self.members:
                return
            if self.kept_name in self.members:
                self.kept_name = None
            title = panel_title(self.members)
            self.setWindowTitle(title)
            self.setObjectName(PANEL_NAME.format(self.kept_name or self.members[0]))
            # In the menu of the panels of QGIS, the name of a section alone would say little.
            self.toggleViewAction().setText(f"FilterMate: {title}")

        # --- events -------------------------------------------------------------------

        def closeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
            super().closeEvent(event)
            self.closed_by_user.emit(self)

        def _dragged(self, event: Any) -> Optional[str]:
            mime = event.mimeData()
            if mime is None or not mime.hasFormat(SECTION_MIME):
                return None
            key = bytes(mime.data(SECTION_MIME)).decode("utf-8")
            return key if self._accepts(key, self) else None

        def dragEnterEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
            if self._dragged(event) is not None:
                event.acceptProposedAction()

        def dragMoveEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
            if self._dragged(event) is not None:
                event.acceptProposedAction()

        def dropEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
            key = self._dragged(event)
            if key is not None:
                event.acceptProposedAction()
                self.section_dropped.emit(key, self)

    return SectionPanel


class SectionPanels:
    """The sections of ``dock`` shown in panels, and the ways there, between them and back."""

    _panels_window: Any = None  # the panels window (ui/layout/panels_window.py), made the first time a panel goes there

    def __init__(self, dock: Any, window: Any = None) -> None:
        from qgis.PyQt.QtCore import QObject
        self._dock = dock
        self._window = window
        self._panels: List[Any] = []  # the oldest first
        self._home: Dict[str, Any] = {}  # the panel each section apart is in
        self._origins: Dict[str, Any] = {}  # the scroll area of the tool box a page came from
        self._dock_minimum: Optional[int] = None  # the minimum height the display profile gave the dock
        self._dock_relaxed = False  # the dock has no minimum of its own for now
        self._hidden_with_dock = False
        self._closing = False
        self._fusing = False
        self._fusion_pending = False
        self._restoring = False  # the places and sizes QGIS kept are taken as they are
        self._merging = False  # every section is put back in the dock, for good (attach_all, apart)
        # No pass before the dock is placed, its panels restored and the window settled (hold, restore, _try_arm):
        # what QGIS put back when it started is taken as it is.
        self._armed = False
        self._arming = False
        self._resize_pending = False
        self._resize_all = False  # every column of FilterMate is sized at the next pass (a setting changed)
        self._resize_seeds: List[Any] = []  # else the columns of these docks, and these if they float
        self._rigid: set = set()  # the dock and the panels that were rigid at the last pass
        self._opened: Dict[Any, Any] = {}  # what each one showed open when last looked at (_note_open)
        self._columns: Dict[Any, List[Any]] = {}  # the column each one was in, the last time it was looked at
        self._after_pass: Any = None  # the docks as the last pass left them (a late pass with nothing moved: none)
        self._press: Any = None  # where the panels were when a mouse button was pressed on one of them
        self._press_token = 0
        # The width of an area before the rows of a section in it were given more (area number: (width before, width
        # after, the dock and the panels of FilterMate then in it)): given back when one of them leaves the area.
        self._widened: Dict[int, Tuple[int, int, frozenset, str]] = {}
        self._held: Dict[Any, int] = {}  # the heights of the panels of QGIS of a column a panel just left
        self._leave_widths: Dict[int, int] = {}  # the width of a widened area when a panel left it
        # The width of each side area just before a change of ours (a section out, a panel moved, closed, a drag
        # started): compared after it, never in an ordinary pass (a separator dragged by the user is no change).
        self._pre_areas: Dict[int, int] = {}
        self._press_leaving: Any = None  # what the panel pressed on would leave, kept if it moves (_on_mouse)
        # Where the panels window stood, maximized or full screen, and the width each panel had in it: what it opens
        # with again (kept while it is closed, or before it is first shown).
        self._window_memory: Dict[str, Any] = {}
        self._window_shown: Tuple[int, ...] = ()  # the width and the height the window was last shown with
        self._window_widths: Dict[str, int] = {}
        self._panel_class = _panel_class()
        owner = self

        class _Watch(QObject):
            def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
                return bool(owner._on_event(watched, event))

        self._watch = _Watch(dock)
        dock.setAcceptDrops(True)  # the chip of a section apart dropped anywhere on the dock: it comes back
        from ..widgets.section_rail import TAKES_SECTIONS
        dock.setProperty(TAKES_SECTIONS, True)  # so the drop is the dock's to take, not the rail's it comes from
        sections = self._sections()
        if sections is not None:
            sections.raise_detached = self.raise_panel  # asked to open, a section apart shows its panel
            # Turned off, a section apart goes back to the dock first; it stays kept as apart, for when it returns.
            sections.bring_back = lambda key: self.attach(key, remember=False)
            sections.on_menu = self._on_chip_menu  # a right click on the chip of a section, in a rail of the dock
            sections.on_dropped = lambda key, _index: self.attach(key)  # a chip of a panel dropped on a rail of the dock
            sections.on_tab_menu = self._on_tab_menu
            sections.on_tab_out = self._on_tab_out
            sections.on_dropped_out = self._on_dropped_out  # a chip of the dock dropped out of every rail and panel
            sections.on_opened = lambda: self._note_open(dock)  # another section open in the dock, or none
        contents = getattr(dock, CONTENTS_NAME, None)
        if contents is not None:
            contents.installEventFilter(self._watch)  # its style sheet changes with the theme
        dock.installEventFilter(self._watch)  # closed, then shown again: its panels follow
        self._watch_float_button(dock)  # floated by its badge: what it leaves is noted at the press
        toolbox = getattr(dock, "toolBox_tabTools", None)
        if toolbox is not None:
            toolbox.currentChanged.connect(self._on_bottom_changed)
        # The dock dropped as a tab of one of its panels. Dragged with the mouse within its area, a docked dock
        # says neither signal: only the one that goes behind the new tab says it is hidden (visibilityChanged).
        for signal in ("topLevelChanged", "dockLocationChanged", "visibilityChanged"):
            getattr(dock, signal).connect(lambda *_args: self._moved(dock))
        for signal in ("topLevelChanged", "dockLocationChanged"):  # floated, docked, put in another area
            getattr(dock, signal).connect(lambda *_args: self._on_located(dock))
        dock.destroyed.connect(self._on_dock_destroyed)

    # --- what is apart ------------------------------------------------------------

    def detached(self) -> Tuple[str, ...]:
        return tuple(key for key in DETACHABLE if key in self._home)

    def groups(self) -> Groups:
        """The panels, each with its sections in the order of its rail."""
        return tuple(tuple(panel.members) for panel in self._panels)

    def kept_apart(self) -> Groups:
        """The panels kept for the next time, each with its sections: those of now, and each section that was
        apart and is turned off, in a panel of its own."""
        return _saved()

    def keep_apart(self, groups: Iterable[Any]) -> None:
        """Keep exactly ``groups`` for the next time (the setup puts back what it found, a section turned off
        included). A name alone is a panel of its own."""
        _save(remembered(groups, (), self._present()))
        _layout_moved(self._dock)

    def panel(self, key: str) -> Any:
        """The panel of QGIS that holds the section ``key``, None when it is in the dock or in the panels window."""
        home = self._home.get(key)
        return None if home is not None and home is self._panels_window else home

    def in_window(self, key: str) -> bool:
        """The panel ``key`` is in the panels window."""
        return self._panels_window is not None and self._home.get(key) is self._panels_window

    def windowed(self) -> Tuple[str, ...]:
        """The panels in the panels window, in the order of its columns."""
        window = self._panels_window
        return tuple(window.members) if window is not None else ()

    def can_detach(self, key: str) -> bool:
        """The section is in the dock and can leave it: not the last one, the dock is never left empty."""
        if key not in DETACHABLE or key in self._home:
            return False
        sections = self._sections()
        if sections is None:
            return False
        if not can_leave(key, self.in_dock()):
            return False
        if key in BOTTOM:
            return self._page_area(key) is not None
        return key in getattr(sections, "_pages", {})

    def in_dock(self) -> Tuple[str, ...]:
        """The sections the dock shows itself: those it has that are neither turned off nor in a panel."""
        return tuple(key for key in self._present() if key not in self._home)

    def keep_one_in_dock(self) -> Optional[str]:
        """The dock is left with no section (one was turned off, a custom panel was deleted): one comes back from its
        panel, EXPLORING first. No choice of the user: it is not kept so for the next time. The section brought back,
        None when the dock needed none."""
        if self._closing or not self._home or self.in_dock():
            return None
        key = comes_back(self.detached())
        if key is not None and self.attach(key, remember=False):
            return key
        return None

    def can_open_window(self) -> bool:
        """A panel made now can go to the panels window: there is a window, or a main window to put one on, and the
        dock holds a section that stays when the new one leaves it (the dock is never left empty)."""
        if self._closing or (self._panels_window is None and self._main_window() is None):
            return False
        return bool(self.in_dock())

    def can_take(self, key: str, panel: Any) -> bool:
        """``panel`` takes the section ``key``: one that can leave the dock, or one of another panel."""
        if key not in DETACHABLE or panel not in self._panels:
            return False
        home = self._home.get(key)
        return self.can_detach(key) if home is None else home is not panel

    # --- out of the dock, between panels, back --------------------------------------

    def detach(self, key: str, remember: bool = True, place: Any = None, named: Optional[str] = None) -> bool:
        """``key`` in a panel of its own: out of the dock, or out of a panel it shares. ``place`` (of the screen):
        the panel floats there. ``named``: the section QGIS keeps the place of the panel under, when it is another
        one (the first of a group, which is not there yet). False when the section cannot move. A panel of the panels
        window comes back to the dock first: the way out every panel takes."""
        if self.in_window(key):
            self.attach(key, remember=False)
            if key in self._home:
                return False
        if key in self._home:
            return self._split(key, remember, place)
        if not self.can_detach(key):
            return False
        window = self._main_window()
        if window is None:
            return False
        self._note_areas(window)  # their widths before the panel is placed (beside the dock, Qt widens the area)
        try:
            panel = self._new_panel(window)
            page = self._out_of_dock(key)
            if page is None:
                self._forget(panel)
                return False
            panel.add(key, page, scrolls(key))
            self._home[key] = panel
            panel.kept_name = named if named != key else None
            panel.retitle()
            self._unpin(key, panel)
            self._after_change(self._dock, panel)  # first: the dock folds what left, and says how much room it can spare
            self._place(panel, window, place)
            if remember:
                self._remember(with_moved(_saved(), self.groups(), (key,)))
            return True
        except RuntimeError:  # the dock went away
            logger.debug("Section %s not detached: the dock went away", key, exc_info=True)
            return False
        except Exception:
            logger.exception("Section %s could not be shown in its own panel", key)
            self._bring_home(key)
            return False

    def move(self, key: str, panel: Any, index: Optional[int] = None, remember: bool = True,
             front: bool = True) -> bool:
        """``key`` into ``panel``, at ``index`` of its rail: from the dock, or from another panel (which goes when
        it gave its last section). ``front``: the panel comes in front of the tabs it shares, with ``key`` open."""
        if not self.can_take(key, panel):
            return False
        source = self._home.get(key)
        self._note_areas(self._main_window())
        try:
            if source is None:
                page = self._out_of_dock(key)
            else:
                self._unhost(key)
                page = source.take(key)
            if page is None:
                return False
            panel.add(key, page, scrolls(key), index)
            self._home[key] = panel
            panel.retitle()
            self._unpin(key, panel)
            if source is not None:
                self._settle_panel(source)
            self._after_change(self._dock if source is None else source, panel)
            if front:
                self.raise_panel(key)
            if remember:
                self._remember(with_moved(_saved(), self.groups(), (key,)))
            return True
        except RuntimeError:
            logger.debug("Section %s not moved: the dock went away", key, exc_info=True)
            return False
        except Exception:
            logger.exception("Section %s could not be moved to another panel", key)
            self._bring_home(key)
            return False

    def _unpin(self, key: str, holder: Any) -> None:
        """``key`` is in ``holder`` now: no other panel waits for it under its name."""
        for panel in self._panels:
            if panel is not holder and panel.kept_name == key:
                panel.kept_name = None
                panel.retitle()

    def _page(self, key: str) -> Any:
        sections = self._sections()
        if sections is not None and key in sections._pages:
            return sections._pages[key]
        from .section_bars import SECTION_PAGES
        return getattr(self._dock, SECTION_PAGES.get(key, ""), None)

    def _bring_home(self, key: str) -> None:
        """A move failed half way: the section goes back to the dock, rather than stay nowhere, or in a panel
        nobody placed."""
        from qgis.PyQt.QtWidgets import QScrollArea
        try:
            try:
                self._unhost(key)
            except RuntimeError:
                raise
            except Exception:
                logger.debug("The buttons of %s were not taken out of its panel", key, exc_info=True)
            self._home.pop(key, None)
            page = self._page(key)
            for panel in self._holders():
                if key in panel.members:
                    panel.take(key)
            sections = self._sections()
            left = key in self._origins if key in BOTTOM else (sections is not None and key in sections.detached)
            if page is not None and left:
                viewport = page.parentWidget()
                area = viewport.parentWidget() if viewport is not None else None
                if isinstance(area, QScrollArea) and area.widget() is page and area is not self._origins.get(key):
                    area.takeWidget()  # of a panel that goes: the page would be deleted with it
                self._into_dock(key, page)
            for panel in self._holders():
                self._rescue(key, panel)
                self._settle_panel(panel)
            self._after_change()
        except RuntimeError:  # the dock went away
            pass
        except Exception:
            logger.exception("Section %s could not be brought back to the dock", key)

    def group(self, key: str, anchor: str) -> bool:
        """``key`` into the panel that holds the section ``anchor``."""
        return self.move(key, self._home.get(anchor))

    def open_smart(self, key: str) -> bool:
        """``key`` out of the dock without saying where: into the panel that holds sections of its stack, else in
        a new one (``smart_group``)."""
        anchor = smart_group(key, self.groups())
        return self.group(key, anchor) if anchor is not None else self.detach(key)

    def arrange(self, groups: Iterable[Sequence[str]], remember: bool = True) -> bool:
        """The panels as ``groups`` says: each group in one panel, its sections in that order, every other section
        back in the dock (the setup puts the sections back where it found them). A section that cannot move (it
        is turned off) stays where it is. True when a section moved."""
        wanted = parse_groups([list(group) for group in groups])
        before = self.groups()
        placed = {key for group in wanted for key in group}
        moved, orders = [], []  # what the profile follows
        for key in self.detached():
            if key not in placed and not self.in_window(key):  # the panels window is no arrangement of the setup
                self.attach(key, remember=False)
                moved.append(key)
        for group in wanted:
            panel = None
            for key in group:
                home = self._home.get(key)
                if panel is None:  # the first one that can be apart gives the group its panel
                    if home is None or any(member not in group for member in home.members):
                        if not self.detach(key, remember=False):
                            continue
                        moved.append(key)
                    panel = self._home.get(key)
                elif home is not panel and self.move(key, panel, remember=False):
                    moved.append(key)
            try:
                order = [key for key in group if panel is not None and key in panel.members]
                if panel is not None and order != list(panel.members):
                    shown = panel.current()
                    panel.set_order(order)
                    panel.rail.set_sections(panel.members)
                    panel.open(shown)
                    panel.retitle()
                    orders.append(order)
            except RuntimeError:  # the panel went away
                pass
        if remember:
            kept = with_moved(_saved(), self.groups(), moved)
            for order in orders:
                kept = with_order(kept, order)
            self._remember(kept)
        return self.groups() != before

    def detach_all(self) -> List[str]:
        """Every section that can leave the dock, taken out: FILTERING, EXPORTING and CONFIGURATION together, as in
        the dock, AGENT in its own panel, or as one of their tabs where it would be the third of a column too short
        for three (``_share_when_short``). EXPLORING stays: the dock is then its panel (it leaves by its own menu
        entry, on purpose); with EXPLORING already apart, the last section stays. Those that left.

        A section that joins a panel is the one it shows, and a place QGIS kept may be behind another tab. What
        was open stays in view: below the section that was open, FILTERING when none was; above AGENT when it
        was, the dock (EXPLORING) otherwise."""
        from qgis.PyQt.QtCore import QTimer
        sections = self._sections()
        agent_open = bool(sections is not None and sections.is_open("agent"))
        try:  # behind the tab of another panel of QGIS (Layers), the dock stays there
            dock_front = self._dock.isVisible() and not self._dock.visibleRegion().isEmpty()
        except RuntimeError:
            dock_front = False
        toolbox = getattr(self._dock, "toolBox_tabTools", None)
        current = toolbox.currentWidget() if toolbox is not None else None
        below = next((key for key in BOTTOM if current is not None
                      and current is self._page(key)), "filtering")
        left = [key for key in would_leave(self.in_dock()) if self.open_smart(key)]
        if left:
            if "agent" in left:  # not the panel the user gave it before
                self._share_when_short()
            self._open_first(below)
            # after QGIS laid the tabs out
            QTimer.singleShot(0, lambda: self._bring_forward(below, agent_open, dock_front))
        return left

    def stack_short(self) -> bool:
        """Separate panels chosen again, on a window that is shorter now or whose three panels are of before: AGENT
        goes with FILTERING where the column has not the height for one more. True when it moved."""
        return self._share_when_short()

    def _share_when_short(self) -> bool:
        """AGENT, just taken out, joins the panel of FILTERING, EXPORTING and CONFIGURATION when the column they
        are in with the dock has not the height for one more (``stack_fits``). It left first: a dock with no height
        to give it, its other sections still in it, had it placed beside, now or another time (``_agent_beside``);
        it goes under them when the column has the height now. It keeps the panel the user put elsewhere: on another
        side, floating, beside. True when it joined."""
        from qgis.PyQt.QtCore import Qt
        window, agent = self._main_window(), self._home.get("agent")
        key = next((name for name in BOTTOM if name in self._home and not self.in_window(name)), None)
        rows = self._home.get(key) if key is not None else None
        if window is None or agent is None or rows is None or rows is agent or len(agent.members) > 1:
            return False
        try:
            self._settle_layouts(window)
            column = [] if rows.isFloating() else self._column(window, rows)
            beside = (agent not in column and not agent.isFloating() and _agent_beside()
                      and window.dockWidgetArea(agent) == window.dockWidgetArea(rows))
            if not column or (agent not in column and not beside):
                return False
            needs = {rows: ROWS_ROOM, agent: AGENT_ROOM}  # the others: the dock, EXPLORING in a panel above it
            ours = [holder for holder in column if holder is self._dock or holder in self._panels]
            room = sum(holder.height() for holder in ours)
            wanted = [needs.get(holder, DOCK_ROOM) for holder in ours + ([agent] if beside else [])]
            if stack_fits(room, wanted):
                if beside:
                    window.splitDockWidget(rows, agent, Qt.Orientation.Vertical)
                    # Not half of the room of FILTERING, whose rows take it back: its need, and half of what is left
                    window.resizeDocks([rows, agent], [ROWS_ROOM, AGENT_ROOM + max(0, room - sum(wanted)) // 2],
                                       Qt.Orientation.Vertical)
                    _agent_beside(False)
                return False
        except RuntimeError:  # a panel went away
            return False
        return self.move("agent", rows, front=False)

    def _open_first(self, below: str) -> Optional[str]:
        """``below`` open in its panel, else FILTERING in its own; the one that was, None when both are in the
        dock."""
        for key in (below, "filtering"):
            panel = self._home.get(key)
            if panel is not None:
                panel.open(key)
                return key
        return None

    def _bring_forward(self, below: str, agent_open: bool, dock_front: bool) -> None:
        if self._closing:
            return
        try:
            key = self._open_first(below)
            if key is not None:
                self.raise_panel(key)
            if agent_open and "agent" in self._home:
                self.raise_panel("agent")
            elif dock_front and not self._dock.isFloating():
                self._dock.raise_()
        except RuntimeError:  # the dock went away
            pass

    def _split(self, key: str, remember: bool, place: Any) -> bool:
        """``key`` out of the panel it shares, in a new one."""
        source = self._home.get(key)
        window = self._main_window()
        if source is None or len(source.members) < 2 or window is None:
            return False
        self._note_areas(window)
        try:
            panel = self._new_panel(window)
            self._unhost(key)
            page = source.take(key)
            panel.add(key, page, scrolls(key))
            self._home[key] = panel
            panel.retitle()
            self._unpin(key, panel)
            self._settle_panel(source)
            self._after_change(source, panel)
            self._place(panel, window, place)
            if remember:
                self._remember(with_moved(_saved(), self.groups(), (key,)))
            return True
        except RuntimeError:
            return False
        except Exception:
            logger.exception("Section %s could not be given its own panel", key)
            self._bring_home(key)
            return False

    def attach(self, key: str, remember: bool = True) -> bool:
        """``key`` back in the dock, folded; its panel goes with its last section (the panels window closes with its
        last panel)."""
        panel = self._home.get(key)
        if panel is None:
            return False
        try:
            try:
                self._unhost(key)
            except RuntimeError:
                raise
            except Exception:  # its page still has to leave: left there, it would go with the panel
                logger.exception("The buttons of %s could not leave its panel", key)
            page = panel.take(key)
            if page is not None:
                self._into_dock(key, page)
        except RuntimeError:
            logger.debug("Section %s not brought back: the dock went away", key, exc_info=True)
        except Exception:
            logger.exception("Section %s could not be brought back to the dock", key)
        self._home.pop(key, None)
        self._rescue(key, panel)
        try:
            if key in panel.members:  # its page did not leave the usual way: the panel does not list it any more
                panel.take(key)
        except RuntimeError:
            pass
        try:
            self._settle_panel(panel)
        except RuntimeError:  # the panel went away: the other sections still have to come back (attach_all)
            logger.debug("The panel of %s was gone when it was settled", key, exc_info=True)
        try:
            self._after_change(panel, self._dock)
        except RuntimeError:
            pass
        except Exception:  # the plugin unloads, its controllers are gone: the other panels still have to go
            logger.debug("The dock was not refreshed after %s came back", key, exc_info=True)
        if remember:
            self._remember(with_moved(_saved(), self.groups(), (key,)))
        return True

    def attach_all(self, remember: bool = True, window: bool = True) -> None:
        """Every section back in the dock. Remembered: none is kept as apart, not even one that is turned off
        now (it used to go back to its panel the day it was turned on again, against this last word), in this project or
        in the others, whatever was apart here: none, or custom panels only.

        Args:
            window: The panels of the panels window too. The setup and the tour leave them there (``window=False``):
                their "everything in FilterMate" is about the panels of QGIS, and "as before" does not reopen it.
        """
        if remember:
            _save(())  # first: the steps of a layout session note what the profile keeps after each move
        self._merging = remember
        try:
            for key in self.detached():
                if window or not self.in_window(key):
                    self.attach(key, remember)
            merged = getattr(getattr(self._dock, "_fm_layout_editor", None), "sections_merged", None)
            if remember and callable(merged):
                merged()
        finally:
            self._merging = False
        if remember:
            _layout_moved(self._dock)

    # --- the panels window ------------------------------------------------------------

    def to_window(self, key: str, remember: bool = True, index: Optional[int] = None, show: bool = True) -> bool:
        """The custom panel ``key`` into the panels window, at ``index`` of its columns (last without one): from the
        dock, or from a panel of QGIS by way of the dock. The window opens with its first panel (``show``). False when
        the panel cannot move: a section of the plugin, the last section of the dock, a page not in the dock."""
        section = REGISTRY.get(key)
        if section is None or not section.custom or self.in_window(key) or self._closing:
            return False
        if key in self._home:
            self.attach(key, remember=False)
            if key in self._home:
                return False
        if not self.can_detach(key):
            return False
        window = self._ensure_window()
        if window is None:
            return False
        try:
            page = self._out_of_dock(key)
            if page is None:
                return False
            window.add(key, page, index)
            self._home[key] = window
            self._after_change(self._dock)  # its buttons go with it, the dock folds what left
            if show:  # asked by the user (a menu entry): in front, its columns fitted again
                self._show_window(front=True, refit=True)
            if remember:
                self._remember()
            return True
        except RuntimeError:  # the dock went away
            logger.debug("Panel %s not put in the panels window: the dock went away", key, exc_info=True)
            return False
        except Exception:
            logger.exception("Panel %s could not be put in the panels window", key)
            self._bring_home(key)
            return False

    def all_to_window(self) -> List[str]:
        """Every custom panel the dock has into the panels window (``window_candidates``), in the order of the
        project; one step of a layout session for all of them. Those that went."""
        mates = [key for key in self._present() if REGISTRY.get(key) is not None and REGISTRY.get(key).custom]
        moved = [key for key in window_candidates(mates, self.in_dock(), self.windowed())
                 if self.to_window(key, remember=False, show=False)]
        if moved:
            self._show_window(front=True, refit=True)
            self._remember()
        return moved

    def window_holds_all(self) -> Optional[bool]:
        """What the button of the panels window says, in the row of tabs of the dock: True while every panel of
        widgets that can be there is in the window, False while one can still go, None when the project has none or
        none can go there (the window would show nothing)."""
        custom = [key for key in self._present() if REGISTRY.get(key) is not None and REGISTRY.get(key).custom]
        if not custom:
            return None
        windowed = self.windowed()
        waiting = window_candidates(custom, self.in_dock(), windowed)
        if not windowed and not waiting:
            return None  # none can leave the dock (it would keep no section): a button that did nothing
        return bool(windowed) and not waiting

    def all_from_window(self) -> List[str]:
        """Every panel of the panels window back in the dock, at its place, as when the window is closed by its
        cross. Those that came back."""
        window = self._panels_window
        if window is None or self._closing:
            return []
        self._keep_window_place()
        members = list(window.members)
        back = [key for key in members if self.attach(key, remember=False)]
        if members:
            self._remember()
        return back

    def back_from_window(self, keys: Sequence[str]) -> List[str]:
        """The button of a block of the window: its panels back in the dock, one step of the layout for both halves
        of a duo, as ``all_from_window``. Those that came back."""
        back = [key for key in keys if self.attach(key, remember=False)]
        if back:
            self._remember()
        return back

    def toggle_window(self) -> None:
        """The button of the panels window: every panel of widgets into the window, in front; with all of them
        there, back to the dock."""
        if self.window_holds_all():
            self.all_from_window()
        else:
            self.show_all_in_window()  # nothing more can go: what it holds comes in front

    def show_all_in_window(self) -> None:
        """The panels window in front with every panel of widgets in it: never back to the dock (the tour)."""
        if self.window_holds_all() or not self.all_to_window():
            self._show_window(front=True)

    def retitle_window(self, key: Optional[str] = None) -> None:
        """A panel renamed: its title in the window too."""
        if self._panels_window is not None:
            self._panels_window.retitle(key)

    def window_state(self) -> Optional[Dict[str, Any]]:
        """What the layout of the project keeps of the panels window (core/modules/panel_layout.py checks it): the
        panels it holds in their order, the width of each, where it stands, maximized or full screen, columns or
        zones, what the user set in zones (of the widgets the project still has), its map shown or not and its width.
        Where it stood and the widths stay known while it is closed: it opens there again. None while it was never
        used (a project that never had it gets no entry for it)."""
        window = self._panels_window
        members = list(window.members) if window is not None else []
        if not members and not self._window_memory and not self._window_widths:
            return None
        if members:
            self._keep_window_place()
        from ...core.modules.panels_window import column_sizes
        state = {name: value for name, value in self._window_memory.items()
                 if name in ("geometry", "sized", "maximized", "full_screen", "layout", "zones", "grid", "map")}
        if window is not None:
            from ...core.modules.window_grid import written
            state["layout"] = window.chosen_layout
            state.pop("map", None)
            if window.map_state():
                state["map"] = window.map_state()
            state.pop("grid", None)
            if window.grid_items:
                state["grid"] = written(window.grid_items)
        if "zones" in state:
            state["zones"] = self._known_adjustments(state["zones"])
            if not state["zones"]:
                del state["zones"]
        if "grid" in state:
            state["grid"] = self._known_tiles(state["grid"])
            if not state["grid"]:
                del state["grid"]
        state["members"] = members
        known = self._window_widths
        state["sizes"] = column_sizes(members, list(known), list(known.values())) if members else []
        return state

    def restore_window(self, state: Any) -> List[str]:
        """The panels window as a layout keeps it (a project read, a step of a layout session put back): the panels it
        names, in that order, that the dock has and can let go; every other panel of the window back in the dock.
        Opened where it stood, maximized or full screen as it was (``core/modules/panels_window.placed``: on the
        screen of QGIS when its screen is gone); shown once already in this project (open, or closed by the user and
        brought back by Undo), it stays where the user had it. In columns or on its page as it says (its page when it
        says nothing, or zones), the tiles of that page as it keeps them, its map shown as it says (hidden when it
        says nothing). Those that came."""
        if self._closing:
            return []
        state = state if isinstance(state, dict) else {}
        sections = self._sections()
        pages = getattr(sections, "_pages", {}) if sections is not None else {}
        present = set(self._present())
        named = [key for key in state.get("members") or () if isinstance(key, str)]
        wanted = [key for index, key in enumerate(named) if key not in named[:index] and key in pages
                  and key in present and REGISTRY.get(key) is not None and REGISTRY.get(key).custom]
        window = self._panels_window
        if window is None or not window.placed:  # what the user did with the window since is not a step: it stays
            from ...core.modules.panels_window import layout_of
            if "geometry" in state:
                self._window_memory.pop("sized", None)  # said of the size that goes
            for name in ("geometry", "sized", "maximized", "full_screen"):
                if name in state:
                    self._window_memory[name] = state[name]
            if "layout" in state:
                self._window_memory["layout"] = layout_of(state["layout"])
            self._window_memory.pop("zones", None)
            zones = self._known_adjustments(state.get("zones"))  # read: of the panels and widgets still there
            if zones:
                self._window_memory["zones"] = zones
            from ...core.modules.window_grid import clean as clean_grid
            self._window_memory.pop("grid", None)
            tiles = clean_grid(state.get("grid"))
            if tiles:
                self._window_memory["grid"] = tiles
            self._window_memory.pop("map", None)
            if state.get("map"):
                self._window_memory["map"] = state["map"]
            if window is not None:
                window.set_layout(state.get("layout"))
                window.set_adjustments(zones)
                window.set_grid(tiles)
                window.set_map_state(state.get("map"))
        sizes = state.get("sizes") or []
        if len(sizes) == len(named):
            self._window_widths.update({key: size for key, size in zip(named, sizes)
                                        if isinstance(size, int) and not isinstance(size, bool) and size > 0})
        for key in self.windowed():
            if key not in wanted:
                self.attach(key, remember=False)
        came = [key for key in wanted if not self.in_window(key) and self.to_window(key, remember=False, show=False)]
        window = self._panels_window
        if window is not None and window.members:
            order = [key for key in wanted if self.in_window(key)]
            moved = order != list(window.members)
            window.set_order(order)
            if not window.isVisible():
                self._show_window()
            elif came or moved:
                self._fit_columns()
        return came

    # The agent sets the page (adapters/agent/dashboard_page.py), and a turn undone puts it back

    def places(self) -> Dict[str, Any]:
        """Where the custom panels are and how the panels window shows its own (core/modules/page_state.py): what a turn
        of the agent keeps before and after it changes them."""
        from ...core.modules.panels_window import clean_adjustments, clean_map, layout_of
        from ...core.modules.window_grid import clean as clean_grid, written
        window, memory = self._panels_window, self._window_memory
        state = {"page": list(self.windowed()), "apart": [list(group) for group in self.groups()],
                 "tab": "dashboard" if window is None else window.tab()}
        if window is None:
            return dict(state, layout=layout_of(memory.get("layout")), grid=clean_grid(memory.get("grid")),
                        zones=clean_adjustments(memory.get("zones")), map=clean_map(memory.get("map")))
        return dict(state, layout=window.chosen_layout, grid=written(window.grid_items),
                    zones=clean_adjustments(window.adjustments), map=window.map_state())

    def put_places(self, state: Dict[str, Any]) -> List[str]:
        """The custom panels where ``state`` says (``places``), the page of the window as it says; one step of the
        layout. The sections of FilterMate stay where they are, so does a panel of QGIS already apart, whatever it
        shares its own with; the window comes in view with its panels, without the focus. A panel back in the dock is
        folded there, as by « Bring back to the dock ». The panels that could not go where it says."""
        custom = [key for key in self._present() if REGISTRY.get(key) is not None and REGISTRY.get(key).custom]
        page = [key for key in state["page"] if key in custom]
        groups = [list(group) for group in state["apart"]]
        apart = [key for group in groups for key in group if key in custom]
        for key in custom:  # first: the dock lets a panel go while it keeps a section
            if key in self._home and key not in page and (key not in apart or self.in_window(key)):
                self.attach(key, remember=False)
        for group in groups:
            for index, key in enumerate(group):
                if key not in custom or key in self._home:
                    continue
                holder = next((self.panel(mate) for mate in group if self.panel(mate) is not None), None)
                if holder is None:
                    self.detach(key, remember=False, named=group[0])
                else:
                    self.move(key, holder, sum(1 for mate in group[:index] if mate in holder.members),
                              remember=False, front=False)
        window = self._ensure_window() if page else self._panels_window
        if window is not None:
            window.set_layout(state["layout"], by_user=True)
            window.set_adjustments(self._known_adjustments(state["zones"]), by_user=True)
            window.set_grid(self._known_tiles(state["grid"]), by_user=True)
            for key in page:
                self.to_window(key, remember=False, show=False)
            window.set_order(page)
            window.set_map_width(state["map"].get("width"), by_user=True)
            window.set_map_shown(bool(state["map"].get("shown")), by_user=True)
        else:  # no window yet: it opens so the day a panel goes there
            from ...core.modules.panels_window import layout_of
            kept = {"layout": state["layout"] if state["layout"] != layout_of(None) else "", "map": state["map"],
                    "zones": self._known_adjustments(state["zones"]), "grid": self._known_tiles(state["grid"])}
            self._window_memory.update({name: value for name, value in kept.items() if value})
            for name in (name for name, value in kept.items() if not value):
                self._window_memory.pop(name, None)
        self._show_window(refit=True)
        if window is not None and window.members:
            window.show_tab(state["tab"])
        self._remember()
        return [key for key in page if not self.in_window(key)] + [
            key for key in apart if key not in page and self.panel(key) is None]

    def put_on_page(self, key: str, on: bool) -> bool:
        """The custom panel ``key`` in the panels window, or back in the dock, from the window or from a panel of QGIS, as
        « Placement ▸ Dashboard » and « Bring back to the dock » do, the window in view without the focus. Whether it is
        there."""
        if on and not self.in_window(key):
            if self.can_open_window() and self.to_window(key, remember=False, show=False):
                self._panels_window.show_tab("dashboard")
                self._show_window(refit=True)
                self._remember()
        elif not on and key in self._home:
            self.attach(key)
        return self.in_window(key) if on else key not in self._home

    def page_cells(self) -> Optional[Dict[str, Any]]:
        """The tiles of the page of the window as it stands, on twelve columns; None while it shows none (no panel in
        it, its columns chosen or needed)."""
        window = self._panels_window
        return window.board.cells() if window is not None and window.shows_board() else None

    def page_columns(self) -> int:
        """The columns the window has room for: twelve, less when it is narrow."""
        window = self._panels_window
        return window.board.shown_columns if window is not None else 0

    def page_in_view(self) -> bool:
        """Whether the page of the window shows now: its tiles can be measured."""
        window = self._panels_window
        return window is not None and window.shows_board() and window.board.area.isVisible()

    def window_in_view(self) -> bool:
        """Whether the panels window is open: not while the dock is closed, nor with no panel in it."""
        return self._panels_window is not None and self._panels_window.isVisible()

    def set_page(self, layout: Optional[str] = None, map_shown: Optional[bool] = None,
                 tiles: Optional[Dict[str, Dict[str, int]]] = None, tab: Optional[str] = None) -> None:
        """The panels window on its page or in columns, its map shown or not, its ``tiles`` where they are asked
        (``Board.put_tiles``), its dashboard or the map of the relations in view (``tab``): what the buttons of its
        banner and « Edit the page » do; kept with the project, but the tab."""
        window = self._panels_window
        if window is None:
            return
        if tab is not None:
            window.show_tab(tab)
        if layout is not None:
            window.show_tab("dashboard")  # not left under the map of the relations: a page not in view is not measured
            window.set_layout(layout, by_user=True)
        if map_shown is not None:
            window.set_map_shown(map_shown, by_user=True)
        if tiles:
            window.board.put_tiles(tiles)
        self._remember()

    def forget_window(self) -> None:
        """Another project: where the panels window of the one that left stood, and the widths of its columns, are
        not those of this one (its layout says them, or the window opens anew). Its panels are back in the dock by
        now (``LayoutEditor.before_project_change``)."""
        self._window_memory, self._window_widths = {}, {}
        window = self._panels_window
        if window is not None and not window.members:
            window.placed = False
            window.set_layout(None)  # its page, unless the layout of the project that comes says columns
            window.set_adjustments(None)  # and its automatic arrangement
            window.set_grid(None)
            window.set_map_state(None)  # its map hidden, unless that layout shows it

    def _holders(self) -> List[Any]:
        """The panels of QGIS, and the panels window when there is one: where a section apart may be."""
        return list(self._panels) + ([self._panels_window] if self._panels_window is not None else [])

    def _ensure_window(self) -> Any:
        if self._panels_window is not None:
            return self._panels_window
        main = self._main_window()
        if main is None:
            return None
        from qgis.PyQt.QtCore import Qt
        from .panels_window import PanelsWindow
        dock = self._dock
        window = PanelsWindow(main, dock)
        contents = getattr(dock, CONTENTS_NAME, None)
        if contents is not None:  # the background of the dock is painted from its style sheet, or not at all
            styled = Qt.WidgetAttribute.WA_StyledBackground
            window.contents.setAttribute(styled, contents.testAttribute(styled))
        window.closed_by_user.connect(self._on_window_closed)
        window.closed_by_application.connect(self._on_window_closed_by_application)
        window.back_asked.connect(self.back_from_window)
        window.menu_asked.connect(lambda key, place: self._popup(key, window, place))
        window.menu_builder = self.build_menu
        window.layout_chosen.connect(self._note_window_layout)
        window.adjusted.connect(self._note_window_adjusted)
        window.map_chosen.connect(self._note_window_map)
        window.splitter.splitterMoved.connect(lambda *_args: self._note_widths())
        # Not watched for its activation: the panel Filter acts for is named by the banner of the window, never
        # guessed from the panel that had the focus when it was activated.
        shortcuts = getattr(dock, "keyboard_shortcuts_for", None)
        if callable(shortcuts):  # F5, Ctrl+Z and Ctrl+Y of the dock, with the focus in the window
            window.shortcuts = shortcuts(window)
        self._panels_window = window
        if "layout" in self._window_memory:
            window.set_layout(self._window_memory["layout"])
        window.set_adjustments(self._window_memory.get("zones"))
        window.set_grid(self._window_memory.get("grid"))
        window.set_map_state(self._window_memory.get("map"))
        self._style_window()
        return window

    def _style_window(self) -> None:
        """The style sheet of the dock, on the contents of the window (they bear the same name)."""
        contents = getattr(self._dock, CONTENTS_NAME, None)
        window = self._panels_window
        if contents is None or window is None:
            return
        sheet = contents.styleSheet()
        if window.contents.styleSheet() != sheet:
            window.contents.setStyleSheet(sheet)

    def _screens(self) -> Tuple[List[Tuple[int, int, int, int]], int]:
        """The room each screen gives windows, and the index of the screen of QGIS."""
        from qgis.PyQt.QtGui import QGuiApplication
        screens = list(QGuiApplication.screens())
        areas = []
        for screen in screens:
            room = screen.availableGeometry()
            areas.append((room.x(), room.y(), room.width(), room.height()))
        here = None
        try:
            main = self._main_window()
            here = main.screen() if main is not None else None
        except (AttributeError, RuntimeError):  # Qt before 5.14, or the window went away
            here = None
        here = here or QGuiApplication.primaryScreen()
        return areas, (screens.index(here) if here in screens else 0)

    def _show_window(self, front: bool = False, refit: bool = False) -> None:
        """The window in view with its panels, opened where it stood, without taking the focus. Not while the dock is
        closed: it comes back with it.

        Args:
            front: The user asked for it (a menu entry): in front, with the focus.
            refit: Its panels changed: its columns at their widths again. Not otherwise: a section opened (by the
                agent, by a session) leaves the widths the user gave them.
        """
        window = self._panels_window
        if window is None or not window.members or self._hidden_with_dock:
            return
        if front:  # a panel was asked for: not left under the map of the relations
            window.show_tab("dashboard")
        if window.isVisible():
            if refit:
                self._fit_columns()
            if front:
                window.bring_forward()
            return
        from qgis.PyQt.QtCore import QRect, QTimer
        from ...core.modules.panels_window import GRID, layout_of, on_its_screen, placed, sized_by_user
        areas, current = self._screens()
        memory = self._window_memory
        sized = sized_by_user(memory.get("geometry"), memory.get("sized"), areas)
        if not sized:  # else, when the project does not say it, it is worked out again: the screens may be others then
            memory["sized"] = False
        # The first time on its page: wide enough for its twelve columns (chosen by Simon on 23/12/2026). Its page
        # as it will show: in columns while a layout session edits the rows of its panels
        on_page = getattr(getattr(window, "board", None), "page_chosen", None)
        rect = placed(memory.get("geometry"), areas, current, len(window.members),
                      grid=bool(on_page()) if callable(on_page) else layout_of(window.chosen_layout) == GRID,
                      sized=sized)
        # Its screen gone, it opens on the screen of QGIS as a window: maximized or full screen there would cover it.
        home = on_its_screen(memory.get("geometry"), areas)
        self._window_shown = ()  # not known while it opens
        window.show_as(QRect(*rect), home and bool(memory.get("maximized")),
                       home and bool(memory.get("full_screen")))
        shown = window.normal_geometry()  # no smaller than its contents let it
        self._window_shown = (shown.width(), shown.height())
        if front:
            window.bring_forward()
        self._fit_columns()
        QTimer.singleShot(0, self._fit_columns)  # again once the window manager has given it its size

    def _fit_columns(self) -> None:
        """Each column at the width it had (in proportion: the splitter fits them to its width); a panel the window
        did not hold yet at the mean width of the others; every column alike when none is known."""
        window = self._panels_window
        try:
            if window is None or not window.members:
                return
            from ...core.modules.panels_window import column_sizes
            known = self._window_widths
            if not window.set_sizes(column_sizes(window.members, list(known), list(known.values()))):
                window.share()
        except RuntimeError:  # the window went away
            pass

    def _note_widths(self) -> None:
        """The widths the user gave the columns, dragging a handle: those they get back (in proportion). Not the room
        the splitter spreads when a column leaves or comes: it would change them each time."""
        window = self._panels_window
        try:
            if window is not None and window.members and window.isVisible():
                self._window_widths.update(zip(window.members, window.sizes()))
        except RuntimeError:
            pass

    def _keep_window_place(self) -> None:
        """Where the window stands, maximized or full screen: what it opens with again. Of another size than it was
        shown with, the user gave it that size (``placed`` widens one nobody sized)."""
        window = self._panels_window
        try:
            if window is None or not getattr(window, "placed", False):
                return  # never shown (the dock closed since the project was read): what the layout said stays
            rect = window.normal_geometry()
            self._window_memory.update(geometry=[rect.x(), rect.y(), rect.width(), rect.height()],
                                       maximized=window.maximized(), full_screen=window.full_screen())
            if self._window_shown and (rect.width(), rect.height()) != self._window_shown:
                self._window_memory["sized"] = True
        except RuntimeError:
            pass

    def _settle_window(self) -> None:
        """A panel left the window: with none left it closes, where it stood kept for the next time."""
        window = self._panels_window
        if window is None or window.members:
            return
        self._keep_window_place()
        window.hide()
        window.window_map.release()  # its canvas is made again when it shows
        window.show_tab("dashboard")  # it opens on its panels the next time, those of another project maybe

    def _on_window_closed(self) -> None:
        """The user closed the panels window: its panels come back to the dock, at their places, once the close event
        is over. Not when QGIS itself closes: they stay in the window for the next time."""
        if self._closing or self._panels_window is None:
            return
        self._keep_window_place()
        from qgis.PyQt.QtCore import QTimer
        QTimer.singleShot(0, self._attach_window_closed)

    def _on_window_closed_by_application(self) -> None:
        """The application closed every window (QApplication.closeAllWindows, as QGIS quits): the panels stay in
        the window. If QGIS goes on (its quitting canceled, a project to save), the window comes back as it was."""
        if self._closing or self._panels_window is None:
            return
        self._keep_window_place()
        from qgis.PyQt.QtCore import QTimer
        QTimer.singleShot(0, self._reopen_window)

    def _reopen_window(self) -> None:
        window, main = self._panels_window, self._main_window()
        try:
            if (self._closing or window is None or main is None or not main.isVisible() or window.isVisible()
                    or not window.members):
                return
        except RuntimeError:
            return
        self._show_window()

    def _note_window_layout(self) -> None:
        """Columns or the page, as the user chose: kept with the other things of the window that are not a step of
        the layout (its place, the widths of its columns), written with the project."""
        window = self._panels_window
        if window is not None:
            self._window_memory["layout"] = window.chosen_layout

    def _note_window_adjusted(self) -> None:
        """A block moved or sized, the tiles of the page set back to the automatic ones: kept as the choice of columns
        or the page is (not a step of the layout, no Undo for it, the project is not said modified for it), written
        with the project."""
        window = self._panels_window
        if window is None:
            return
        if window.adjustments:
            self._window_memory["zones"] = dict(window.adjustments)
        else:
            self._window_memory.pop("zones", None)
        if window.grid_items:
            from ...core.modules.window_grid import written
            self._window_memory["grid"] = written(window.grid_items)
        else:
            self._window_memory.pop("grid", None)

    def _note_window_map(self) -> None:
        """The map of the window shown or hidden, or given a width: kept as the choice of columns or the page is,
        written with the project."""
        window = self._panels_window
        if window is None:
            return
        if window.map_state():
            self._window_memory["map"] = window.map_state()
        else:
            self._window_memory.pop("map", None)

    def _known_adjustments(self, adjustments: Any) -> Dict[str, Any]:
        """``adjustments`` of the widgets and the panels the project still has: a widget or a panel removed takes what
        was set for it along."""
        from ...core.modules.panels_window import clean_adjustments, pruned
        adjustments = clean_adjustments(adjustments)
        modules = getattr(self._dock, "_fm_modules", None)
        tabs = getattr(modules, "_tabs", None)
        if not isinstance(tabs, dict) or not tabs:  # its panels not read yet: nothing is known gone
            return adjustments
        known = [row_id for tab in tabs.values() for row_id in getattr(tab, "_rows", {})]
        return pruned(adjustments, known, ["module_" + module_id for module_id in tabs])

    def forget_panels(self, keys: Iterable[str], rows: Iterable[str] = ()) -> None:
        """Panels and widgets deleted, or made anew under the name of one deleted: the place and the width the user
        gave the blocks of ``keys`` in the window, the tile and the place of the widgets ``rows``, never inherited by
        one made later under the same name (ModulesController.save)."""
        from ...core.modules.panels_window import forgotten
        from ...core.modules.window_grid import clean as clean_grid, head_of, read as read_grid, written
        from ...adapters.modules import pages_store
        from ...core.modules import page_state
        keys, rows = list(keys), list(rows)
        pages_store.write_pages(page_state.forgotten(pages_store.read_pages(), keys, rows))  # those under a name too
        gone = set(rows) | {head_of(key) for key in keys}  # their tiles on the page, the heads of the panels

        def tiles_left(value: Any) -> Dict[str, Any]:
            return written({name: cell for name, cell in read_grid(value).items() if name not in gone})

        window = self._panels_window
        if window is not None:
            try:
                window.set_adjustments(forgotten(window.adjustments, keys, rows), by_user=True)  # the memory follows
                if gone & set(window.grid_items):
                    window.set_grid(tiles_left(written(window.grid_items)), by_user=True)
                self._page_changed(window)
            except RuntimeError:  # the window gone with the main window of QGIS, before the plugin unloads
                pass
            return
        if self._window_memory.get("zones"):
            self._window_memory["zones"] = forgotten(self._window_memory["zones"], keys, rows)
            if not self._window_memory["zones"]:
                del self._window_memory["zones"]
        if self._window_memory.get("grid"):
            self._window_memory["grid"] = clean_grid(tiles_left(self._window_memory["grid"]))
            if not self._window_memory["grid"]:
                del self._window_memory["grid"]

    def follow_rows(self, moved: Dict[str, str]) -> None:
        """Widgets gone to another panel (``{id before: id now}``, model.renamed_rows): each keeps its tile on the page
        of the window under its new id, and what the zones kept of it; what was kept under that id before (a widget
        deleted) is not inherited."""
        from ...core.modules.panels_window import followed as zones_followed
        from ...core.modules.window_grid import clean as clean_grid, read as read_grid, renamed, written

        def followed(items: Dict[str, Any]) -> Dict[str, Any]:
            kept = {name: cell for name, cell in items.items() if name not in moved.values()}
            for old, new in moved.items():
                kept = renamed(kept, old, new)
            return kept

        if not moved:
            return
        from ...adapters.modules import pages_store
        from ...core.modules import page_state
        pages_store.write_pages(page_state.followed(pages_store.read_pages(), moved))  # the pages under a name too
        window = self._panels_window
        if window is not None:
            try:
                zones = zones_followed(window.adjustments, moved)
                if zones != window.adjustments:
                    window.set_adjustments(zones, by_user=True)
                items = followed(window.grid_items)
                if items != window.grid_items:
                    window.set_grid(written(items), by_user=True)  # the memory follows
                self._page_changed(window)
            except RuntimeError:  # the window gone with the main window of QGIS, before the plugin unloads
                pass
            return
        if self._window_memory.get("zones"):
            self._window_memory["zones"] = zones_followed(self._window_memory["zones"], moved)
        if self._window_memory.get("grid"):
            self._window_memory["grid"] = clean_grid(written(followed(read_grid(self._window_memory["grid"]))))
            if not self._window_memory["grid"]:
                del self._window_memory["grid"]

    @staticmethod
    def _page_changed(window: Any) -> None:
        """The page of ``window`` changed by something else than its edit: its banner says its steps again
        (PanelsBoard.page_changed)."""
        changed = getattr(getattr(window, "board", None), "page_changed", None)
        if callable(changed):
            changed()

    def _known_tiles(self, value: Any) -> Dict[str, Any]:
        """The tiles of the page (``grid``) of the widgets and the panels the project still has, and of the map: a tile
        left by a widget deleted is not kept with the project."""
        from ...core.modules.panels_window import MAP
        from ...core.modules.window_grid import clean as clean_grid, head_of, read as read_grid, written
        modules = getattr(self._dock, "_fm_modules", None)
        tabs = getattr(modules, "_tabs", None)
        if not isinstance(tabs, dict) or not tabs:  # its panels not read yet: nothing is known gone
            return clean_grid(value)
        known = {MAP} | {row_id for tab in tabs.values() for row_id in getattr(tab, "_rows", {})}
        known |= {head_of("module_" + module_id) for module_id in tabs}
        return written({name: cell for name, cell in read_grid(value).items() if name in known})

    def page_step(self, command: str) -> bool:
        """Ctrl+Z (``undo``) or Ctrl+Y (``redo``) with the keyboard in the panels window while its page is edited: a
        step of the page, not of a filter. False elsewhere: the keys do what they do."""
        from qgis.PyQt.QtWidgets import QApplication
        window = self._panels_window
        try:
            if window is None or not window.board.editing:
                return False
            focus = QApplication.focusWidget()
            if not (QApplication.activeWindow() is window or (focus is not None and window.isAncestorOf(focus))):
                return False
            (window.board.page_undo if command == "undo" else window.board.page_redo)()
            return True
        except RuntimeError:
            return False

    def _attach_window_closed(self) -> None:
        window, main = self._panels_window, self._main_window()
        try:
            if self._closing or window is None or main is None or not main.isVisible() or window.isVisible():
                return
            members = list(window.members)
        except RuntimeError:
            return
        for key in members:
            self.attach(key, remember=False)
        if members:
            self._remember()

    def _drop_window(self) -> None:
        """The plugin unloads, or the dock went: the window goes, with what it still holds (nothing once its panels
        are back in the dock)."""
        window, self._panels_window = self._panels_window, None
        if window is None:
            return
        try:
            window.board.release_all()  # any control still lent goes back to its row (none once they are home)
            window.window_map.release()  # its canvas, and what it follows of the project, before the window goes
            window.hide()
            window.setParent(None)
            window.deleteLater()
        except RuntimeError:  # gone with the main window of QGIS
            pass

    def shutdown(self) -> None:
        """The plugin unloads: the sections go back to the dock and their panels go, what was apart stays saved."""
        self._closing = True
        self.attach_all(remember=False)
        self._drop_window()

    def restore(self, groups: Optional[Iterable[Sequence[str]]] = None) -> List[str]:
        """The panels of the last time, with their sections in their order: those that are in the dock by now
        (AGENT comes after the others). Called when the dock is built, and again when AGENT is installed or a section
        turned on. ``groups``: those of a project that has a layout of its own, instead of those of the profile. The
        places and sizes QGIS kept are taken as they are: nothing is resized here (``resize_soon``)."""
        restored: List[str] = []
        if not self._dock_placed():
            return restored
        kept = _saved() if groups is None else groups
        self._restoring = True
        try:
            return self._restore(restored, kept, self._staying([*kept, self.detached()]), remember=groups is None)
        finally:
            self._restoring = False
            self._arm_soon()  # the start is over once the window has settled
            _layout_moved(self._dock)  # the configuration may name another layout than the panels of the last time

    def _dock_placed(self) -> bool:
        """False while the dock is not in the window of QGIS yet: its panels are placed after it."""
        try:
            return self._dock.parentWidget() is not None
        except RuntimeError:
            return False

    def _staying(self, groups: Iterable[Sequence[str]], window: Sequence[str] = ()) -> Optional[str]:
        """The section that stays in the dock where ``groups``, and the custom panels that the panels window holds,
        would leave it none: EXPLORING first, not the last one that could not go. None when another one is there."""
        gone = {key for group in groups for key in group}.union(window)
        here = self._present()
        return comes_back([key for key in here if key not in window]) if gone.issuperset(here) else None

    def _restore(self, restored: List[str], groups: Iterable[Sequence[str]], staying: Optional[str],
                 remember: bool) -> List[str]:
        for group in groups:
            panel = next((self._home[key] for key in group if key in self._home), None)
            came = False
            for position, key in enumerate(group):
                if key in self._home or key == staying:
                    continue
                if panel is None:
                    # Under the name of the first section of the group, there or not yet: where QGIS kept it.
                    done = self.detach(key, remember=False, named=group[0])
                else:  # at its place among those that are there, behind the tab the panel may share
                    index = sum(1 for mate in group[:position] if mate in panel.members)
                    done = self.move(key, panel, index=index, remember=False, front=False)
                if done:
                    restored.append(key)
                    panel = self._home[key]
                    came = True
            try:
                if came and panel is not None and panel.members:
                    panel.open(panel.members[0])  # not the last one that came
            except RuntimeError:
                pass
        self._fuse_tabbed(remember=remember)  # panels QGIS put back as tabs of each other (an older arrangement) merge
        return restored

    def restore_kept(self) -> List[str]:
        """The panels kept for the next start, those only: a project without a layout of its own is opened, maybe after
        one that had its own."""
        return self.show_only(_saved()) if self._dock_placed() else []

    def show_only(self, groups: Iterable[Sequence[str]], window: Sequence[str] = ()) -> List[str]:
        """The panels ``groups``, those only: a project is opened, or a step of a layout session put back. Nothing of it
        is kept for the next time. A section that is where they say does not move, whatever the order they come in.
        With every section apart (the custom panel that held the dock is gone), one stays in the dock (``_staying``).

        Args:
            window: The custom panels that the panels window holds then (``restore_window`` puts them there). The others
                come back to the dock first: one of them may be what holds it.
        """
        before = self.groups()
        for key in self.windowed():
            if key not in window:
                self.attach(key, remember=False)
        wanted = [tuple(group) for group in groups]
        staying = self._staying(wanted, window)
        homes = {key: group for group in wanted for key in group if key != staying}
        placed: List[Tuple[str, ...]] = []
        for panel in self.groups():
            home = next((homes[key] for key in panel if key in homes and homes[key] not in placed), ())
            stay = [key for key in home if key in panel and key != staying]
            if stay == [key for key in panel if key in stay]:
                placed.append(home)
            else:
                stay = []  # in another order: put again
            for key in panel:
                if key not in stay:
                    self.attach(key, remember=False)
        self._restoring = True
        try:
            restored = self._restore([], wanted, staying, remember=False)
        finally:
            self._restoring = False
        if self.groups() != before:
            self._resize_soon()  # not a start of QGIS: sized as after any move
        return restored

    # --- the pages, out of the dock and back -----------------------------------------

    def _out_of_dock(self, key: str) -> Any:
        """The page of ``key``, out of its stack; its chip leaves the rail of the dock."""
        sections = self._sections()
        if key in BOTTOM:
            area = self._page_area(key)
            if area is None or sections is None:
                return None
            toolbox = self._dock.toolBox_tabTools
            page = self._page(key)
            if toolbox.currentWidget() is page:  # before its item is turned off: QToolBox would open the next one
                toolbox.setCurrentWidget(sections._nothing)
            toolbox.setItemEnabled(toolbox.indexOf(page), False)
            self._origins[key] = area
            area.takeWidget()
            sections.detached.add(key)
            return page
        page = sections._pages.get(key) if sections is not None else None
        if page is None:
            return None
        was_open = sections.is_open(key)
        sections.release_top(key)
        sections.detached.add(key)
        if was_open:
            if key == "agent" and sections.has_tabs():
                sections.give_back_dock()  # the panels it held come back, as when its button is clicked again
            elif "exploring" not in sections.detached:
                sections.rest_top()  # in its own panel, EXPLORING stays where the user put it
        return page

    def _into_dock(self, key: str, page: Any) -> None:
        sections = self._sections()
        if sections is not None:
            sections.detached.discard(key)
        if key in BOTTOM:
            area = self._origins.pop(key, None)
            toolbox = self._dock.toolBox_tabTools
            if area is None:  # never left in a panel that goes: it waits in the tool box, hidden
                page.setParent(toolbox)
                page.hide()
                return
            area.setWidget(page)
            page.show()
            toolbox.setItemEnabled(toolbox.indexOf(self._page(key)), True)
            return
        if sections is None:
            return
        sections.place_top(key)  # under the rail, or under its header when the headers are stacked

    def _unhost(self, key: str) -> None:
        """The bar of the buttons of ``key`` leaves its panel before its page does (it would go with its column)."""
        bars = self._bars()
        if bars is not None:
            bars.host(key, None)

    def _rescue(self, key: str, panel: Any) -> None:
        """Nothing of the dock stays in a panel that goes away: left there, it would be deleted with it. What the
        way back did not take (it failed half way) waits hidden in the dock."""
        try:
            from qgis.PyQt.QtWidgets import QScrollArea
            from .section_bars import SECTION_BUTTONS, SECTION_PAGES
            dock = self._dock
            sections = self._sections()
            page = (getattr(dock, SECTION_PAGES[key], None) if key in SECTION_PAGES
                    else getattr(sections, "_pages", {}).get(key))
            bars = self._bars()
            left = [page, bars.frame(key) if bars is not None else None]
            left += [getattr(dock, name, None) for name in SECTION_BUTTONS.get(key, ())]
            home = getattr(dock, CONTENTS_NAME, None) or dock
            for widget in left:
                if widget is None or not panel.isAncestorOf(widget):
                    continue
                logger.warning("FilterMate: %s was left in the panel of %s; kept in the dock, hidden",
                               widget.objectName(), key)
                viewport = widget.parentWidget()
                area = viewport.parentWidget() if viewport is not None else None
                if isinstance(area, QScrollArea) and area.widget() is widget:
                    area.takeWidget()
                widget.setParent(home)
                widget.hide()
        except RuntimeError:  # the dock went away
            pass
        except Exception:
            logger.exception("The panel of %s could not be emptied", key)

    # --- the panels ---------------------------------------------------------------

    def _rename_from_chip(self, key: str) -> bool:
        """A double click on the chip of a section in the rail of a panel of QGIS: its rename, for a custom panel."""
        modules = getattr(self._dock, "_fm_modules", None)
        return modules is not None and bool(modules.rename_from_tab(key))

    def _new_panel(self, window: Any) -> Any:
        from qgis.PyQt.QtCore import Qt
        dock = self._dock
        panel = self._panel_class(window, self.can_take, self._dark, getattr(dock, "_icon_manager", None))
        contents = getattr(dock, CONTENTS_NAME, None)
        if contents is not None:  # the background of the dock is painted from its style sheet, or not at all
            styled = Qt.WidgetAttribute.WA_StyledBackground
            panel.widget().setAttribute(styled, contents.testAttribute(styled))
        self._style(panel)
        panel.closed_by_user.connect(self._on_panel_closed)
        panel.section_dropped.connect(lambda key, target: self._waits(key) or self.move(key, target))
        panel.rail.reordered.connect(lambda order, target=panel: self._on_reordered(target, order))
        panel.rail.dropped_in.connect(lambda key, index, target=panel: self._waits(key) or self.move(key, target, index))
        panel.rail.dropped_out.connect(self._on_dropped_out)
        panel.rail.menu_requested.connect(lambda key, place, target=panel: self._popup(key, target, place))
        panel.rail.on_rename = self._rename_from_chip  # a double click renames a custom panel, as in the dock
        # Dropped as a tab of another FilterMate panel, or of the dock (visibilityChanged: see the dock above).
        for signal in ("topLevelChanged", "dockLocationChanged", "visibilityChanged"):
            getattr(panel, signal).connect(lambda *_args, mover=panel: self._moved(mover))
        for signal in ("topLevelChanged", "dockLocationChanged"):  # floated, docked, put in another area
            getattr(panel, signal).connect(lambda *_args, mover=panel: self._on_located(mover))
            getattr(panel, signal).connect(lambda *_args, mover=panel: self._put_elsewhere(mover))
        panel.opened.connect(self._note_open)  # another of its sections open: by its rail, the agent, a script
        panel.installEventFilter(self._watch)  # dropped with the mouse within its area: no signal says so
        self._watch_float_button(panel)
        # Its tab selected: Qt shows nothing again (the page behind a tab was never hidden), so the page is told.
        panel.visibilityChanged.connect(lambda visible, host=panel: self._on_panel_visible(host, visible))
        shortcuts = getattr(dock, "keyboard_shortcuts_for", None)
        if callable(shortcuts):  # F5, Ctrl+Z and Ctrl+Y of the dock, with the focus in the panel
            panel.shortcuts = shortcuts(panel)
        panel.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)  # group, merge: on its title
        panel.customContextMenuRequested.connect(lambda pos, host=panel: self._show_panel_menu(host, pos))
        rails = getattr(dock, "_fm_rails", None)
        if isinstance(rails, list):
            rails.append(panel.rail)  # its icons follow the theme, as those of the rails of the dock
        self._panels.append(panel)
        return panel

    def _dark(self) -> bool:
        return bool(getattr(getattr(self._dock, "_icon_manager", None), "is_dark_mode", False))

    def _settle_panel(self, panel: Any) -> None:
        """After a section left ``panel``: it goes with its last one, else it is named after those left."""
        if panel is self._panels_window:
            self._settle_window()
            return
        if panel.members:
            panel.retitle()
        else:
            self._forget(panel)

    def _leaving(self, panel: Any) -> Any:
        """What ``panel`` leaves if it leaves its column now: the column, the heights of the panels of QGIS in it
        before Qt gives them its room, the width of its area. None when there is nothing to note (floating, not on
        screen, PANEL_SIZING = manual)."""
        window = self._main_window()
        if window is None or not self._armed or not self._auto() or panel.isFloating():
            return None
        column = self._column(window, panel)
        if not column:
            return None
        area = window.dockWidgetArea(panel)
        held = {dock: dock.height() for dock in column
                if dock is not panel and dock is not self._dock and dock not in self._panels}
        return panel, column, held, _area_number(area), self._area_width(window, area)

    def _keep_leaving(self, leaving: Any) -> None:
        """``leaving`` (``_leaving``) noted: the pass that follows gives the room of the panel to the elastic panels
        of FilterMate, the panels of QGIS keep the heights they had (``_held``); a widened area compares the width
        it had then with the one it was given (``_give_back_widths``)."""
        if leaving is None:
            return
        panel, column, held, number, width = leaving
        self._columns[panel] = column
        for dock, height in held.items():
            self._held.setdefault(dock, height)
        if number in self._widened:
            self._leave_widths.setdefault(number, width)

    def _watch_float_button(self, holder: Any) -> None:
        """The float button of ``holder``: a press on it floats it, and takes the press for itself."""
        try:
            from qgis.PyQt.QtWidgets import QAbstractButton
            button = holder.findChild(QAbstractButton, "qt_dockwidget_floatbutton")
            title = getattr(holder, "_fm_title_bar", None)
            for one in (button, getattr(title, "float_button", None)):
                if one is not None:
                    one.installEventFilter(self._watch)
        except RuntimeError:  # the panel went away
            pass

    def _note_leaving(self, panel: Any) -> None:
        """``panel`` is about to leave its column (back in the dock, closed): what it leaves, noted now."""
        self._keep_leaving(self._leaving(panel))

    def forget_sizes(self) -> None:
        """PANEL_SIZING changed: nothing noted under the other mode is used (heights and widths of minutes ago)."""
        self._widened, self._held, self._leave_widths, self._pre_areas = {}, {}, {}, {}
        self._press, self._press_leaving = None, None
        self._rigid = set()

    def _forget(self, panel: Any) -> None:
        try:  # the docks it shared its column with take its room: sized again
            window = self._main_window()
            if window is not None and self._armed and not self._closing and not panel.isFloating():
                self._note_leaving(panel)
                # Closed by its cross, it is hidden already and in no column: the one noted when it closed.
                column = self._column(window, panel) or self._columns.get(panel, [])
                self._resize_soon([dock for dock in column if dock is not panel])
        except RuntimeError:  # the panel went away
            pass
        self._opened.pop(panel, None)
        self._columns.pop(panel, None)
        self._rigid.discard(panel)
        if panel in self._panels:
            self._panels.remove(panel)
        rails = getattr(self._dock, "_fm_rails", None)
        if isinstance(rails, list) and panel.rail in rails:
            rails.remove(panel.rail)
        try:
            panel.closed_by_user.disconnect(self._on_panel_closed)
        except (TypeError, RuntimeError):
            pass
        try:
            window = self._main_window()
            if window is not None:
                window.removeDockWidget(panel)
            panel.setParent(None)
            panel.deleteLater()
        except RuntimeError:
            pass

    def _place(self, panel: Any, window: Any, place: Any = None) -> None:
        """Where QGIS remembers the panel; else below the dock when the dock can spare the height, beside it
        otherwise. ``place``: floating there (a chip dropped out of every panel). Never as a tab of the dock or of
        another panel of FilterMate: they would merge."""
        from qgis.PyQt.QtCore import QPoint, Qt
        # restoreDockWidget before any addDockWidget, which forgets the place QGIS kept. So not iface.addDockWidget:
        # the panel is listed in the menu of the panels by hand.
        _list_panel(window, panel)
        dock = self._dock
        area = window.dockWidgetArea(dock)
        docked = area != Qt.DockWidgetArea.NoDockWidgetArea and not dock.isFloating()
        target = area if docked else Qt.DockWidgetArea.RightDockWidgetArea
        if place is not None:
            window.addDockWidget(target, panel)
            self._float(panel, place - QPoint(max(FLOATING_SIZE[0], dock.width()) // 2, 12), place)
            panel.show()
        elif all(not REGISTRY.get(key).custom for key in panel.members) and window.restoreDockWidget(panel):
            panel.show()
            if self._tabbed_with_ours(panel, window):
                # The place QGIS kept is a tab of the dock or of another panel (it merged there once): a new one.
                self._place_new(panel, window, target, docked)
        else:
            self._place_new(panel, window, target, docked)
        if self._hidden_with_dock:
            panel.hide()  # the dock is closed: its panels come back with it
            self._offer(panel, False)

    def _place_new(self, panel: Any, window: Any, target: Any, docked: bool) -> None:
        """A first place for ``panel``: below the dock or beside it, above it with EXPLORING (what it selects
        stays over FILTERING, which works on it); where that makes it a tab of the dock (the dock shares its tabs
        with other panels of QGIS, and a panel split from a tab is one more tab), at the end of the area, then
        across it, then floating beside the dock."""
        from qgis.PyQt.QtCore import QPoint, Qt
        dock = self._dock
        window.addDockWidget(target, panel)
        beside = False  # beside the dock for want of height, not by choice (``_share_when_short``)
        manual = not self._auto()  # else EXPLORING gets what the next pass (resize_soon) leaves it
        if docked and not window.tabifiedDockWidgets(dock):
            room = dock.height()
            wanted = 0 if STAYS in panel.members else self._height_below(panel)
            if STAYS in panel.members:
                # Qt splits the room of the first of the two and moves the second one into it. The panel first
                # takes its place in the room of the dock, under it; then the dock comes under the panel. (The
                # panel left at the end of the area, the dock went down there with it, below the panels of QGIS
                # that were under it.)
                share = max(PANEL_MIN_HEIGHT, int(room * EXPLORING_SHARE))
                window.splitDockWidget(dock, panel, Qt.Orientation.Vertical)
                window.splitDockWidget(panel, dock, Qt.Orientation.Vertical)
                if manual and room - share >= PANEL_MIN_HEIGHT:
                    window.resizeDocks([panel, dock], [share, room - share], Qt.Orientation.Vertical)
            elif wanted:  # the room of the dock shared: the section at its own height, the dock keeps the larger part
                # (In auto too: an elastic panel, AGENT, keeps this share afterwards, rather than half of the room.)
                window.splitDockWidget(dock, panel, Qt.Orientation.Vertical)
                height = min(wanted, room - self._minimum(dock))  # wanted alone in manual
                if height >= PANEL_MIN_HEIGHT:  # else the pass takes the room from EXPLORING above the dock
                    window.resizeDocks([dock, panel], [room - height, height], Qt.Orientation.Vertical)
            else:
                window.splitDockWidget(dock, panel, Qt.Orientation.Horizontal)
                beside = True
        if "agent" in panel.members:
            _agent_beside(beside)
        panel.show()
        if not self._tabbed_with_ours(panel, window):
            return
        window.addDockWidget(target, panel)
        if not self._tabbed_with_ours(panel, window):
            return
        upright = target in (Qt.DockWidgetArea.LeftDockWidgetArea, Qt.DockWidgetArea.RightDockWidgetArea)
        window.addDockWidget(target, panel, Qt.Orientation.Horizontal if upright else Qt.Orientation.Vertical)
        if not self._tabbed_with_ours(panel, window):
            return
        corner = dock.mapToGlobal(QPoint(0, 0))
        self._float(panel, corner - QPoint(max(FLOATING_SIZE[0], dock.width()) + 12, 0), corner)

    def _float(self, panel: Any, corner: Any, place: Any) -> None:
        """``panel`` floating with its corner at ``corner``, whole on the screen that holds ``place``."""
        panel.setFloating(True)
        panel.resize(max(FLOATING_SIZE[0], self._dock.width()), FLOATING_SIZE[1])
        panel.move(self._on_screen(corner, panel.width(), panel.height(), place))

    def _tabbed_with_ours(self, panel: Any, window: Any) -> bool:
        """``panel`` is a tab of the dock or of another panel of FilterMate: they would merge at once."""
        try:
            layout = window.layout()
            if layout is not None:
                layout.activate()  # the tabs are read from the layout once it is applied, not from what was asked
            mates = window.tabifiedDockWidgets(panel)
        except (RuntimeError, AttributeError):
            return False
        return any(mate is self._dock or mate in self._panels for mate in mates)

    @staticmethod
    def _on_screen(corner: Any, width: int, height: int, place: Any) -> Any:
        """``corner`` brought back so that a window of this size is whole on the screen that holds ``place``."""
        try:
            from qgis.PyQt.QtCore import QPoint
            from qgis.PyQt.QtGui import QGuiApplication
            screen = QGuiApplication.screenAt(place) or QGuiApplication.primaryScreen()
            if screen is None:
                return corner
            area = screen.availableGeometry()
            return QPoint(*floating_corner((corner.x(), corner.y()), (width, height),
                                           (area.left(), area.top(), area.right(), area.bottom())))
        except Exception:
            return corner

    def _height_below(self, panel: Any) -> int:
        """The height ``panel`` gets below the dock, 0 when the dock cannot spare it (``panel_height``)."""
        dock = self._dock
        contents = dock.widget()
        if contents is not None and contents.layout() is not None:
            contents.layout().activate()  # the minimum of the dock without the section that just left it
        room = dock.height()
        spare = room - self._minimum(dock)
        window = self._main_window()
        if self._auto() and window is not None:
            # The pass that follows shares the column: what the dock and the panels of FilterMate in it have above
            # their minimum (EXPLORING above the dock held to FILTERING) can go to the panel. Not what the panels of
            # QGIS have: the dock would give it, below its minimum, before the pass gives it back. Beside then.
            column = [other for other in self._column(window, dock) or [dock]
                      if other is not panel and (other is dock or other in self._panels)]
            room = sum(other.height() for other in column)
            spare = sum(other.height() - self._minimum(other) for other in column)
        return panel_height(panel.widget().sizeHint().height() + TITLE_ROOM, room, spare)

    def relax_dock(self, profile_applied: bool = False) -> None:
        """With EXPLORING, FILTERING, EXPORTING or CONFIGURATION in a panel, the dock needs less height than its
        display profile asks for all of them (600 px in the normal one): no minimum of its own, Qt then holds it
        to what its contents need. The profile's minimum comes back with the last of them. ``profile_applied``:
        the dimensions of a profile were just applied, the minimum of the dock is the one to give back."""
        try:
            dock = self._dock
            apart = any(key != "agent" for key in self._home)  # AGENT alone apart leaves the dock as tall as ever
            if profile_applied or (apart and self._dock_minimum is None):
                # Read once per profile: afterwards Qt writes what the contents need, and a minimum read again
                # after sections went, came back and went again was no longer the one of the profile. Not a
                # minimum of 0: it is the one given up while sections are apart, when the profile set none.
                if dock.minimumHeight() > 0:
                    self._dock_minimum = dock.minimumHeight()
            if apart:
                if dock.minimumHeight() > 0:
                    dock.setMinimumHeight(0)
                self._dock_relaxed = True
            elif self._dock_relaxed:
                self._dock_relaxed = False
                if self._dock_minimum is not None:
                    dock.setMinimumHeight(self._dock_minimum)
        except RuntimeError:  # the dock went away
            pass

    def find_children(self, *args: Any, **kwargs: Any) -> list:
        """What the panels hold, looked for as ``QObject.findChildren`` does: the widgets of a section apart are no
        longer children of the dock, whose passes of style, size and icons look for them through it."""
        from qgis.PyQt.QtCore import Qt
        direct = Qt.FindChildOption.FindDirectChildrenOnly
        for value in list(args) + list(kwargs.values()):
            try:
                if value == direct:
                    return []  # the direct children of the dock only: none of them is in a panel
            except Exception:  # nosec B112 - a value that cannot be compared is not the option
                continue
        found: list = []
        for panel in self._holders():
            try:
                found.extend(panel.findChildren(*args, **kwargs))
            except RuntimeError:  # a panel that is going away
                pass
        return found

    # --- the heights: each panel at the height of what it shows ----------------------------------------------------

    def _auto(self) -> bool:
        return panel_sizing(getattr(self._dock, "CONFIG_DATA", None)) == PANEL_SIZING_AUTO

    def hold(self) -> None:
        """The dock is being placed in the window of QGIS (``place_dock``): no pass until its panels are restored and
        the window settled (``restore``, ``_try_arm``). Placing it says it moved; QGIS puts back sizes of its own."""
        self._armed = False

    def _arm_soon(self) -> None:
        if self._armed or self._arming or self._closing:
            return
        from qgis.PyQt.QtCore import QTimer
        self._arming = True
        QTimer.singleShot(STARTUP_SETTLE_MS, self._try_arm)

    def _try_arm(self) -> None:
        """The start is over: the dock is placed, its panels are restored, the window settled, no dialog (a message
        of the new version) holds the loop, no button of the mouse is down. What each one shows and where it is
        from now on is what a change is compared with."""
        from qgis.PyQt.QtCore import QTimer
        from qgis.PyQt.QtWidgets import QApplication
        if self._closing:
            self._arming = False
            return
        if QApplication.activeModalWidget() is not None or _mouse_down():
            QTimer.singleShot(STARTUP_SETTLE_MS // 3, self._try_arm)
            return
        self._arming = False
        self._armed = True
        try:  # every one, closed or hidden too: its first change after this is compared with what it showed
            for holder in [self._dock] + [panel for panel in self._panels if panel.members]:
                self._opened.setdefault(holder, self._open_state(holder))
            self._remember_columns()
            window = self._main_window()
            if window is not None:
                self._settle_layouts(window)
            self._pre_areas = {}  # noted while the panels of the last time were restored: QGIS gave those widths
            self._after_pass = self._snapshot()
        except RuntimeError:  # the dock went away
            pass
        except Exception:  # called by a timer: never up to the error dialog of QGIS
            logger.exception("The panels of FilterMate could not take note of the start")

    def resize_soon(self) -> None:
        """The dock and the panels sized again, every column of them, once the layout of what changed is applied: a
        setting changed what they all show (a section turned on or off, the height of the rows, the place of the
        buttons, the display profile, the configuration read again, PANEL_SIZING back to auto)."""
        self._resize_soon()

    def _resize_soon(self, seeds: Any = None, late: bool = False, unless_still: bool = False) -> None:
        """A pass of ``_resize_now`` on the next turn of the loop of Qt, after the layout of what changed: one for
        any number of changes. ``seeds``: the docks whose columns are sized again (and those of them that float),
        every column of FilterMate with None. ``late``: once a panel dropped with the mouse is plugged
        (``FUSION_SETTLE_MS``); ``unless_still``: not then when nothing moved since the last pass. Nothing before the start is over
        (``hold``), nor while the panels of the last time are restored: QGIS gives them the places and sizes it
        kept."""
        if self._closing or not self._armed or self._restoring:
            return
        from qgis.PyQt.QtCore import QTimer
        if late:
            QTimer.singleShot(FUSION_SETTLE_MS, lambda: self._late(seeds, unless_still))
            return
        if seeds is None:
            self._resize_all = True
        else:
            self._resize_seeds.extend(seed for seed in seeds if seed is not None and seed not in self._resize_seeds)
        if not self._resize_pending:
            self._resize_pending = True
            QTimer.singleShot(0, self._resize_now)

    def _late(self, seeds: Any, unless_still: bool) -> None:
        try:
            if unless_still and self._after_pass is not None and self._snapshot() == self._after_pass:
                return  # the pass of the change itself saw the docks as they are now
            self._resize_soon(seeds)
        except RuntimeError:  # the dock went away
            return
        except Exception:  # called by a timer: never up to the error dialog of QGIS
            logger.exception("A late pass of the panels of FilterMate could not be asked for")

    def _resize_now(self) -> None:
        """The columns of the window asked for shared again (``column_heights``): a rigid one (FILTERING or
        EXPORTING open, their rows at their own height) at the height it needs, the rest to the elastic ones of
        FilterMate, else to the other panels of QGIS; a column narrower than what a section asks for made wider. A
        floating one at its own height (``floating_height``). Nothing with ``APP.DOCKWIDGET.PANEL_SIZING`` =
        ``manual``, nor while a button of the mouse is down (a panel dragged by its title, a chip): again after."""
        self._resize_pending = False
        everything, seeds = self._resize_all, self._resize_seeds
        self._resize_all, self._resize_seeds = False, []
        if self._closing or not self._armed or self._restoring or not self._auto():
            return  # a pass asked for before hold(), or before the panels of the last time were restored
        try:
            self._resize_columns(everything, seeds)
        except RuntimeError:  # the dock went away
            pass
        except Exception:  # called by a timer: never up to the error dialog of QGIS
            logger.exception("The panels of FilterMate could not be sized")

    def _resize_columns(self, everything: bool, seeds: List[Any]) -> None:
        if self._drag_running() or _mouse_down():
            self._resize_soon(None if everything else seeds, late=True)
            return
        window = self._main_window()
        if window is None:
            return
        self._settle_layouts(window)
        self._give_back_widths(window)  # first: a column still too narrow afterwards is made wider again
        self._settle_layouts(window)
        if not self._home:
            self._held, self._pre_areas = {}, {}
            self._rigid.discard(self._dock)  # in one piece it is elastic
            return  # the dock in one piece is never resized nor moved, only given back a width it was given
        self._note_beside(window)
        holders = self._containers()
        done: List[Any] = []
        wider: List[Any] = []
        seen: Dict[Any, str] = {}
        for seed in (holders if everything else seeds):
            try:
                if not seed.isVisible():
                    continue  # closed, gone, or the panel of a section that came back
                if seed.isFloating():
                    if seed in holders:
                        self._size_floating(seed, seen)
                    continue
                column = self._column(window, seed)
                if column and not any(column == other for other in done):
                    done.append(column)
                    if self._size_column(window, column, seen):
                        wider.append(seed)
            except RuntimeError:  # a dock or a panel went away: the other columns are still sized
                continue
            except Exception:
                logger.exception("A column of the panels of FilterMate could not be sized")
        for holder, kind in seen.items():
            if kind == RIGID:
                self._rigid.add(holder)
            else:
                self._rigid.discard(holder)
        self._pre_areas = {}
        self._settle_layouts(window)  # the docks as the layout leaves them, not as they were asked
        self._remember_columns()
        self._after_pass = self._snapshot()
        if wider:  # the heights read again once the rows have followed their new width (one more pass)
            self._resize_soon(wider)

    @staticmethod
    def _settle_layouts(window: Any) -> None:
        """What is asked of the layouts applied now: the heights are read from them."""
        from qgis.PyQt.QtCore import QCoreApplication, QEvent
        request = int(getattr(QEvent.Type.LayoutRequest, "value", QEvent.Type.LayoutRequest))
        for _round in range(3):  # a layout applied asks its parent's again
            QCoreApplication.sendPostedEvents(None, request)
            layout = window.layout()
            if layout is not None:
                layout.activate()

    def _containers(self) -> List[Any]:
        """The dock and the panels that hold sections, those on screen (or behind a tab: Qt calls them visible)."""
        holders = [self._dock] + [panel for panel in self._panels if panel.members]
        window = self._main_window()
        return [holder for holder in holders if holder.isVisible()
                and (window is None or holder.isFloating() or self._in_front(window, holder))]

    def _in_front(self, window: Any, dock: Any) -> bool:
        """``dock`` is not behind the tab of another one: Qt calls a dock behind a tab visible, and moves it out of
        the window; its visible region is empty."""
        if not self._tab_mates(window, dock):
            return True
        return window.rect().intersects(dock.geometry()) and dock.x() >= 0 and dock.y() >= 0 \
            and not dock.visibleRegion().isEmpty()

    def _area_docks(self, window: Any, area: Any) -> List[Any]:
        """The docks of QGIS in ``area`` of the window, on screen: of a group of tabs, the one in front."""
        from qgis.PyQt.QtWidgets import QDockWidget
        docks = []
        # Not FindDirectChildrenOnly: given that way, PyQt found no dock at all (QGIS stable, 19 November 2026).
        for dock in window.findChildren(QDockWidget):
            try:
                if dock.parentWidget() is window and dock.isVisible() and not dock.isFloating() and dock.height() > 0 \
                        and window.dockWidgetArea(dock) == area and self._in_front(window, dock):
                    docks.append(dock)
            except RuntimeError:  # a dock going away
                continue
        return docks

    def _column(self, window: Any, holder: Any) -> List[Any]:
        """The docks stacked with ``holder`` in its area, top to bottom (``column_of``); one for a group of tabs."""
        docks = self._area_docks(window, window.dockWidgetArea(holder))
        if holder not in docks:
            return []
        rects = [(dock.x(), dock.y(), dock.width(), dock.height()) for dock in docks]
        return [docks[index] for index in column_of(docks.index(holder), rects)]

    def _remember_columns(self) -> None:
        """The column of each one now: a panel moved later sizes again the one it left too."""
        window = self._main_window()
        if window is None:
            return
        self._columns = {holder: ([] if holder.isFloating() else self._column(window, holder))
                         for holder in self._containers()}

    def _snapshot(self) -> Any:
        """The docks of the window, where they are and how large: a late pass with nothing changed is not needed."""
        from qgis.PyQt.QtWidgets import QDockWidget
        window = self._main_window()
        if window is None:
            return None
        return tuple((dock.objectName(), dock.isFloating(), dock.geometry().getRect())
                     for dock in window.findChildren(QDockWidget) if dock.parentWidget() is window and dock.isVisible())

    @staticmethod
    def _tab_mates(window: Any, dock: Any) -> List[Any]:
        """The docks ``dock`` shares its tabs with, on screen or not (Qt 5 keeps hidden docks in a group of tabs)."""
        return [mate for mate in window.tabifiedDockWidgets(dock) if mate.isVisible()]

    def _tab_room(self, window: Any, dock: Any) -> int:
        """The height of the bar of the tabs ``dock`` shares, 0 without one: Qt sizes the group with it."""
        if not self._tab_mates(window, dock):
            return 0
        from qgis.PyQt.QtWidgets import QTabBar
        rect = dock.geometry()
        for bar in window.findChildren(QTabBar):
            area = bar.geometry()
            if bar.parentWidget() is window and bar.isVisible() and min(area.right(), rect.right()) - max(area.left(), rect.left()) > 0 \
                    and (abs(area.top() - rect.bottom()) <= 12 or abs(area.bottom() - rect.top()) <= 12):
                return area.height()
        return 0

    def _size_column(self, window: Any, column: List[Any], seen: Dict[Any, str]) -> bool:
        """``column`` shared again (``column_heights``). A group of tabs is a panel of QGIS, even with a panel of
        FilterMate in front: its height is that of the other tabs too. Docks side by side are one row of the
        column: elastic when one of them is, rigid at the need of the tallest one otherwise (the others keep room
        under their rows: they cannot be shorter than the row), a panel of QGIS when one is. First the column is
        made as wide as the rows of the sections it holds need (``_widen_column``): the heights are those of the
        rows at that width. True when the column was made wider."""
        from qgis.PyQt.QtCore import Qt
        widened = self._widen_column(window, column)
        area = self._area_docks(window, window.dockWidgetArea(column[0]))
        docks, slots = [], []
        for dock in column:
            tab = self._tab_room(window, dock)
            slot = dock.height() + tab
            # The docks beside it share its height: one row of the column, sized for all of them.
            # (Same top and height, another left: a tab of its group has the same place, a dock across several rows
            # another height.)
            row = [dock] + [other for other in area if other not in column and abs(other.y() - dock.y()) <= 2
                            and abs(other.height() - dock.height()) <= 2 and abs(other.x() - dock.x()) > 2]
            kinds = []
            for one in row:
                if (one is dock and tab) or not (one is self._dock or one in self._panels) or self._tab_room(window, one):
                    kinds.append((OTHER, self._minimum(one), 0))
                    continue
                kind, need, minimum = self._measure(one)
                seen[one] = kind
                kinds.append((kind, minimum, need))
            minimum = max(entry[1] for entry in kinds) + tab
            if any(entry[0] == OTHER for entry in kinds):
                held = self._held.pop(dock, None)  # its height before a panel left the column, when one did
                docks.append((OTHER, minimum, 0, slot if held is None else held + tab))
            elif any(entry[0] == ELASTIC for entry in kinds):
                docks.append((ELASTIC, minimum, 0, slot))
            else:  # rigid side by side: the row for the one that needs the most, none cut
                docks.append((RIGID, minimum, max(entry[2] for entry in kinds), slot))
            slots.append(slot)
        heights = column_heights(docks, sum(slots))
        if any(abs(height - slot) > 1 for height, slot in zip(heights, slots)):
            window.resizeDocks(column, heights, Qt.Orientation.Vertical)
        return widened

    def _widen_column(self, window: Any, column: List[Any]) -> bool:
        """``column`` as wide as the rows of the sections of FilterMate in it need, when it is narrower (never made
        narrower); the width of its area before is kept, to be given back (``_give_back_widths``)."""
        from qgis.PyQt.QtCore import Qt
        where = window.dockWidgetArea(column[0])
        if where not in self._areas():
            return False  # a top or bottom area: its docks share a row, their width is another axis
        wide = [dock for dock in column if (dock is self._dock or dock in self._panels) and not self._tab_room(window, dock)]
        narrow = [(dock, self._width_need(dock)) for dock in wide]
        narrow = [(dock, width) for dock, width in narrow if width > dock.width() + 1]
        if not narrow:
            return False
        before = self._area_width(window, where)
        window.resizeDocks([dock for dock, _width in narrow], [width for _dock, width in narrow],
                           Qt.Orientation.Horizontal)
        self._settle_layouts(window)
        kept = self._widened.get(_area_number(where))
        after = self._area_width(window, where)
        if kept:
            self._widened[_area_number(where)] = (kept[0], after, kept[2] | frozenset(self._ours_in(window, where)), kept[3])
        else:
            self._widened[_area_number(where)] = (before, after, frozenset(self._ours_in(window, where)), "rows")
        return after > before  # not when the window had no width to give: no pass after it then

    def _area_width(self, window: Any, area: Any) -> int:
        """From the left edge of the leftmost dock of ``area`` to the right edge of the rightmost one."""
        docks = self._area_docks(window, area)
        return max(dock.x() + dock.width() for dock in docks) - min(dock.x() for dock in docks) if docks else 0

    def _ours_in(self, window: Any, area: Any) -> List[Any]:
        """The dock and the panels of FilterMate docked in ``area``, in front (not behind the tab of another)."""
        return [holder for holder in [self._dock] + list(self._panels)
                if holder.isVisible() and not holder.isFloating() and window.dockWidgetArea(holder) == area
                and self._in_front(window, holder)]

    @staticmethod
    def _areas() -> List[Any]:
        """The side areas: the only ones whose width is noted, given and given back (the docks of a top or bottom
        area share a row: their width is another axis)."""
        from qgis.PyQt.QtCore import Qt
        return [Qt.DockWidgetArea.LeftDockWidgetArea, Qt.DockWidgetArea.RightDockWidgetArea]

    def _note_areas(self, window: Any) -> None:
        """The widths of the side areas just before a change of ours (a section out, a panel moved, closed, a drag
        started, the panels of the last time restored): the first one noted since the last pass is kept."""
        try:
            if window is None or not self._armed or not self._auto():
                return
            for area in self._areas():
                if self._ours_in(window, area):
                    self._pre_areas.setdefault(_area_number(area), self._area_width(window, area))
        except RuntimeError:  # the dock went away
            pass

    def _beside(self, window: Any, area: Any) -> bool:
        """A dock or a panel of FilterMate in ``area`` has another dock beside it (same top and height)."""
        docks = self._area_docks(window, area)
        return any(other is not holder and abs(other.y() - holder.y()) <= 2 and abs(other.height() - holder.height()) <= 2
                   and abs(other.x() - holder.x()) > 2 for holder in self._ours_in(window, area) for other in docks)

    def _note_beside(self, window: Any) -> None:
        """A change of ours made a side area wider (Qt gives a panel put beside the dock its own width, over the
        map): its width just before that change is kept, given back once nothing of FilterMate is beside another
        dock there any more (``_give_back_widths``). Measured around that change only: an ordinary pass notes
        nothing, a separator dragged by the user is no change."""
        for area in self._areas():
            number = _area_number(area)
            before = self._pre_areas.get(number)
            if before is None or number in self._widened or not self._ours_in(window, area):
                continue
            width = self._area_width(window, area)
            if width > before + 4 and self._beside(window, area):
                self._widened[number] = (before, width, frozenset(self._ours_in(window, area)), "beside")

    def _give_back_widths(self, window: Any) -> None:
        """An area made wider for the rows of a section (``_size_column``) gets its width back once the dock or a
        panel that was in it then has left it (back in the dock, closed, moved elsewhere): placed beside the dock,
        FILTERING took half of its width, both halves were made wide enough for their rows, and the dock alone
        afterwards kept the width of both (a few cycles took half of the map). Not when the user changed that width
        since: then the record is dropped."""
        from qgis.PyQt.QtCore import Qt
        for number, (before, after, members, kind) in list(self._widened.items()):
            area = next((where for where in self._areas() if _area_number(where) == number), None)
            present = set(self._ours_in(window, area)) if area is not None else set()
            width = self._area_width(window, area) if area is not None else 0
            # Still there: the panels it was widened for (rows too wide), or something of ours beside another dock.
            still = (self._beside(window, area) if kind == "beside" else members <= present) if area is not None else False
            if still and width:
                if abs(width - after) > 4:  # the user dragged its edge: that width is theirs
                    del self._widened[number]
                    self._leave_widths.pop(number, None)
                continue
            del self._widened[number]  # one of them left: Qt has given its width to the others, or part of it
            docks = self._area_docks(window, area) if area is not None else []
            leaving = self._leave_widths.pop(number, after)  # the width of the area when it left
            if docks and abs(leaving - after) <= 4 and before < width:
                # The whole width of the area: a dock across it (the dock alone, once the panel beside it left).
                across = max(docks, key=lambda dock: dock.width())
                window.resizeDocks([across], [before - (width - across.width())], Qt.Orientation.Horizontal)

    def _size_floating(self, holder: Any, seen: Dict[Any, str]) -> None:
        """A floating panel (or the dock) at the height of what it shows (``floating_height``), never narrower than
        its rows, whole on its screen."""
        from qgis.PyQt.QtGui import QGuiApplication
        kind, need, minimum = self._measure(holder)
        seen[holder] = kind
        screen = QGuiApplication.screenAt(holder.geometry().center()) or QGuiApplication.primaryScreen()
        frame = holder.frameGeometry().height() - holder.height()  # the title bar the window manager adds
        available = screen.availableGeometry().height() - frame if screen is not None else 0
        # Fresh: elastic now and rigid at the last pass (CONFIGURATION opened where FILTERING was). Not a dock QGIS
        # restored floating, never seen rigid: its height is the one QGIS kept.
        height = floating_height(kind, minimum, need, holder.height(), holder.sizeHint().height(),
                                 holder in self._rigid, available)
        width = max(holder.width(), self._width_need(holder))
        if abs(height - holder.height()) > 1 or width != holder.width():
            holder.resize(width, height)
            corner = self._on_screen(holder.pos(), width, height, holder.geometry().center())
            if corner != holder.pos():
                holder.move(corner)

    @staticmethod
    def _minimum(dock: Any) -> int:
        return max(dock.minimumHeight(), dock.minimumSizeHint().height())

    def _measure(self, holder: Any) -> Tuple[str, int, int]:
        """``(kind, need, minimum)`` of the dock or of a panel. Rigid with FILTERING or EXPORTING open and nothing
        else: it needs its height but what its scroll area has more than the rows need at their own height (more
        when they are cut and scroll), whether they are spread over the section (``SECTION_HEIGHT`` = ``fill``) or
        one gap apart (``fit``). Elastic otherwise: EXPLORING, AGENT and CONFIGURATION use any height."""
        minimum = self._minimum(holder)
        page = self._rigid_page(holder)
        if page is None:
            return ELASTIC, 0, minimum
        return RIGID, holder.height() - self._room_under(page), minimum

    def _open_page(self, holder: Any) -> Any:
        """The page of the section of the lower stack open in ``holder`` (FILTERING, EXPORTING, CONFIGURATION),
        None when none is."""
        if holder is self._dock:
            sections = self._sections()
            key = sections.bottom_key() if sections is not None else None
            if key in self._home:
                return None
        else:
            key = holder.current()
        page = self._page(key) if key in BOTTOM else None
        return page if page is not None and page.isVisible() else None

    def _rigid_page(self, holder: Any) -> Any:
        """The page of FILTERING or EXPORTING, when it is all ``holder`` opens; None otherwise. Its rows spread
        (``SECTION_HEIGHT`` = ``fill``, the default) or not, it is rigid: rows spread over a tall column are the same
        empty space as a band under them."""
        from .mockup_layout import ROW_SECTIONS
        if holder is self._dock:
            sections = self._sections()
            if sections is None or any(sections._open_in_stack(key) for key in sections._pages if key not in BOTTOM):
                return None  # AGENT or EXPLORING open above
        page = self._open_page(holder)
        return page if page is not None and any(page is self._page(key) for key in ROW_SECTIONS) else None

    def _width_need(self, holder: Any) -> int:
        """How wide ``holder`` has to be for the rows of its open section, in their scroll area, not to be cut on
        the right: its width, and what the page asks for more than its viewport has."""
        page = self._open_page(holder)
        viewport = page.parentWidget() if page is not None else None
        if viewport is None or not isinstance(viewport.parentWidget(), _scroll_area_class()):
            return holder.width()
        return holder.width() + max(0, page.minimumSizeHint().width() - viewport.width())

    @staticmethod
    def _room_under(page: Any) -> int:
        """The height its scroll area (the tool box, or the column of a panel) has more than the rows of ``page``
        need at their own height (``rows_height``): left empty under them, or spread between them; less than 0 when
        the rows are cut and scroll."""
        from .mockup_layout import rows_height
        viewport = page.parentWidget()
        area = viewport.parentWidget() if viewport is not None else None
        if not isinstance(area, _scroll_area_class()) or area.widget() is not page:
            return 0
        return viewport.height() - rows_height(page)

    def _places(self) -> Dict[Any, Any]:
        """Where the dock and each panel are: floating, or in which area and column, with which tabs. The same
        after a tab is selected or a separator dragged; another after a panel is dropped elsewhere."""
        window = self._main_window()
        places: Dict[Any, Any] = {}
        if window is None:
            return places
        for holder in self._containers():
            if holder.isFloating():
                places[holder] = ("floating", ())
                continue
            column = tuple(self._column(window, holder))
            mates = tuple(sorted(mate.objectName() for mate in self._tab_mates(window, holder)))
            places[holder] = ((_area_number(window.dockWidgetArea(holder)), column, mates), column)
        return places

    def _on_mouse(self, pressed: bool, holder: Any = None) -> None:
        """A dock dropped with the mouse within its area (as a tab, or above another one) says nothing: where the
        panels are is compared from the press to the end of the drop, and those that moved are sized again with
        the columns they left and joined. A click, or a separator dragged, changes nothing of it: the sizes the user
        set stay. A press whose release never came is forgotten after a while."""
        if not self._auto() or not self._armed:
            return
        from qgis.PyQt.QtCore import QTimer
        if pressed:
            try:
                self._press = self._places()
                self._note_areas(self._main_window())  # their widths before a drop beside a dock
                # What it would leave if it is dragged away (or floated by a double click): kept if it moves.
                self._press_leaving = self._leaving(holder) if holder is not None else None
            except Exception:  # never in the way of a click (a dock going away raises RuntimeError)
                self._press, self._press_leaving = None, None
            self._press_token += 1
            token = self._press_token
            QTimer.singleShot(PRESS_FORGET_MS, lambda: self._forget_press(token))
            return
        before, self._press = self._press, None
        leaving, self._press_leaving = self._press_leaving, None
        if not before:
            return

        def compare() -> None:
            try:
                if self._closing:
                    return
                after = self._places()
                moved = [one for one in before if before[one][0] != after.get(one, (None,))[0]]
                if leaving is not None and leaving[0] in moved:
                    self._keep_leaving(leaving)  # the column it left: its room to the elastic panels
                if holder in moved and "agent" in getattr(holder, "members", ()):
                    _agent_beside(False)  # dropped there by the user
                seeds = moved + [dock for one in moved for dock in before.get(one, (None, ()))[1]]
                if seeds:
                    self._resize_soon(seeds)
            except Exception:  # the dock went away (RuntimeError): nothing to size
                logger.debug("The panels were not compared after a drop", exc_info=True)
        QTimer.singleShot(FUSION_SETTLE_MS, compare)  # once the drop is plugged

    def _forget_press(self, token: int) -> None:
        if token == self._press_token:
            self._press, self._press_leaving = None, None

    def _put_elsewhere(self, panel: Any) -> None:
        """``panel`` floats, or is in another area than the dock: AGENT is no longer beside it for want of height."""
        try:
            window = self._main_window()
            if "agent" in panel.members and window is not None and (
                    panel.isFloating() or window.dockWidgetArea(panel) != window.dockWidgetArea(self._dock)):
                _agent_beside(False)
        except RuntimeError:  # the dock or the panel went away
            pass

    def _on_located(self, holder: Any) -> None:
        """``holder`` floated, docked or put in another area: it is sized again with the column it left and the one
        it joined, once a drop with the mouse is plugged."""
        if not self._armed or self._restoring or self._closing:
            return
        self._resize_soon([holder] + list(self._columns.get(holder, [])), late=True, unless_still=True)

    def _open_state(self, holder: Any) -> Any:
        if holder is self._dock:
            sections = self._sections()
            if sections is None:
                return None
            return (tuple(key for key in sections._pages if key not in BOTTOM and sections._open_in_stack(key)), sections.bottom_key())
        return holder.current()

    def _note_open(self, holder: Any) -> None:
        """What ``holder`` shows open may have changed (a chip, a header, the agent, a script): sized again with its
        column when it did. A click on what was open already changes nothing, nor does the dock in one piece
        (nothing in it is rigid)."""
        modules = getattr(self._dock, "_fm_modules", None)
        if modules is not None and holder is not self._dock:
            modules.section_opened(holder.current())
        try:
            state = self._open_state(holder)
        except RuntimeError:  # the dock or the panel went away
            return
        before = self._opened.get(holder, _UNSEEN)
        self._opened[holder] = state
        if before is _UNSEEN or before == state or (holder is self._dock and not self._home):
            return
        sections = self._sections()
        if holder is not self._dock and sections is not None and not self._restoring:
            try:
                # Chosen in the rail of its panel, a click: its mate comes too, even under AGENT. Opened there by the
                # agent or a script: the mate waits, as any panel that other code opens.
                sections.pair(state, by_user=bool(getattr(holder, "by_user", False)))
            except RuntimeError:  # the dock or the panel went away
                return
        self._resize_soon([holder])

    # --- merged when put together ---------------------------------------------------

    def _moved(self, mover: Any) -> None:
        """A panel, or the dock, was dropped somewhere: as a tab of another one of FilterMate, they merge. Looked
        at once the drop is over, and again once Qt has plugged it: dropped with the mouse, a dock is a tab only
        when the animation of its drop ends (QGIS LTR, 17 November 2026), after the signal."""
        if self._closing or self._fusion_pending:
            return
        self._fusion_pending = True
        from qgis.PyQt.QtCore import QTimer
        QTimer.singleShot(0, lambda: self._fuse_tabbed(mover))
        QTimer.singleShot(FUSION_SETTLE_MS, lambda: self._fuse_tabbed(mover, late=True))

    def _fuse_tabbed(self, mover: Any = None, late: bool = False, remember: bool = True) -> bool:
        """Merge the panels of FilterMate that are tabs of each other, or of the dock (``fusion``). True when some
        were. ``late``: the second look, once the drop is plugged (the first one let other moves be looked at).
        ``remember``: not when a project is opened, which is no gesture."""
        if not late:
            self._fusion_pending = False
        if self._closing or self._fusing:
            return False
        if self._drag_running():
            # A chip is being dragged, and the loop of its drag runs this timer: a merge now could delete the
            # panel whose rail started the drag, under it. Looked at again once the drag is over.
            from qgis.PyQt.QtCore import QTimer
            QTimer.singleShot(FUSION_SETTLE_MS, lambda: self._fuse_tabbed(mover, late=True, remember=remember))
            return False
        window = self._main_window()
        if window is None:
            return False
        self._fusing = True
        merged, moved = False, []
        try:
            for _round in range(2 * len(DETACHABLE)):
                order = list(self._panels)
                tabbed = [[mate for mate in window.tabifiedDockWidgets(panel)] for panel in order]
                with_dock = [panel for panel, mates in zip(order, tabbed) if self._dock in mates]
                step = fusion(order, tabbed, with_dock, mover)
                if step is None:
                    break
                source, target = step
                for key in list(source.members):
                    moved.append(key)
                    if target is None:
                        self.attach(key, remember=False)
                    else:
                        self.move(key, target, remember=False)
                if source in self._panels:  # a section that could not move: stop, rather than turn in circles
                    break
                merged = True
        except RuntimeError:  # the dock or a panel went away
            pass
        finally:
            self._fusing = False
        if merged and remember:
            self._remember(with_moved(_saved(), self.groups(), moved))
        return merged

    # --- the dock around ----------------------------------------------------------

    def _after_change(self, *touched: Any) -> None:
        """The buttons follow their section, the stacks of the dock take the room of what left or make room for
        what came back. ``touched``: the dock and the panels a section left or joined, sized again with their
        columns (every column without them: a move that failed half way). The panels window is in no column of the
        main window: the dock is sized in its stead."""
        dock = self._dock
        if touched and self._panels_window is not None:
            touched = tuple(holder for holder in touched if holder is not self._panels_window) or (dock,)
        manager = getattr(dock, "_action_bar_manager", None)
        if manager is not None:
            manager.sync_sections()
            bars = manager.section_bars()
            if bars is not None:
                for key, panel in self._home.items():
                    bars.host(key, panel.box_layout(key))
                bars.settle()
        select = getattr(dock, "select_tabTools_index", None)
        if callable(select) and not self._closing:  # not while the plugin unloads: its controllers are gone
            select()  # the buttons of a section apart act whatever is open in the dock
        self.relax_dock()
        sections = self._sections()
        if sections is not None:
            sections.refresh_rails()  # the chip of a section apart leaves its rail; with none left below, the
            # upper stack takes the dock
        self._resize_soon(list(touched) if touched else None)  # at the height of what they show now

    def _present(self) -> List[str]:
        """The sections this dock has, in it or apart: not AGENT, FILTERING or EXPORTING when they are turned off."""
        from .section_bars import SECTION_PAGES
        sections = self._sections()
        pages = getattr(sections, "_pages", {}) if sections is not None else {}
        shown = getattr(sections, "section_shown", None)
        return [key for key in DETACHABLE
                if (key in pages or getattr(self._dock, SECTION_PAGES.get(key, ""), None) is not None)
                and not (callable(shown) and shown(key) is False)]

    def _remember(self, kept: Optional[Groups] = None) -> None:
        """A move is over: the project keeps its layout, and the profile ``kept``, what it had with the sections of
        FilterMate that moved (``with_moved``, ``with_order``); none is given where custom panels only move.

        The profile is what the projects without a layout of their own show: a section moved in one that has its own
        gave all those apart there to the others, or took theirs from them."""
        if kept is not None and kept != _saved():
            _save(kept)
        _layout_moved(self._dock)
        editor = getattr(self._dock, "_fm_layout_editor", None)
        if editor is not None:
            editor.sections_changed()

    def apart(self, kept: Sequence[Sequence[str]]) -> Groups:
        """The panels as a project keeps them: as they are now, those it has first and in its order, and the sections
        ``kept`` as apart that are turned off, in their panel again the day they are turned on (``remembered``); none of
        those once every section was put back in the dock (``attach_all``)."""
        now = remembered(self.groups(), () if self._merging else kept, self._present(), custom=True)
        places = {key: place for place, group in enumerate(kept) for key in group}
        return tuple(sorted(now, key=lambda group: min(places.get(key, len(kept)) for key in group)))

    def _bars(self) -> Any:
        manager = getattr(self._dock, "_action_bar_manager", None)
        return manager.section_bars() if manager is not None else None

    def _sections(self) -> Any:
        return getattr(self._dock, "_fm_sections", None)

    def _main_window(self) -> Any:
        if self._window is not None:
            return self._window
        try:
            from qgis.utils import iface
            return iface.mainWindow() if iface is not None else None
        except Exception:
            return None

    def _page_area(self, key: str) -> Any:
        """The scroll area QToolBox wraps the page of ``key`` in, None when the page is not in it."""
        from qgis.PyQt.QtWidgets import QScrollArea
        toolbox = getattr(self._dock, "toolBox_tabTools", None)
        page = self._page(key)
        if toolbox is None or page is None or toolbox.indexOf(page) < 0:
            return None
        if not toolbox.isItemEnabled(toolbox.indexOf(page)):
            return None  # a section turned off is not shown anywhere
        viewport = page.parentWidget()
        area = viewport.parentWidget() if viewport is not None else None
        return area if isinstance(area, QScrollArea) and area.widget() is page else None

    def zones_focus(self) -> Any:
        """The keyboard in the panels window showing zones: the panel (``module_…``) of the control lent to them it
        is in, None in none of them (its banner, an empty place, the map of the relations whatever the window shows
        under it); False when the keyboard is elsewhere. Ctrl+Z, Ctrl+Y and Ctrl+Shift+E there act on that panel,
        or on none: never on the panel open in the dock."""
        from qgis.PyQt.QtWidgets import QApplication
        from ..widgets.tab_chain import opener
        window, focus = self._panels_window, QApplication.focusWidget()
        try:
            on_map = window is not None and window.tab() == "relations"
            if window is None or not (window.board.active or on_map):
                return False
            if focus is None:  # the control lost it with the operation under way: for no other panel meanwhile
                return None if QApplication.activeWindow() is window else False
            focus = opener(focus)
            if not (focus is window or window.isAncestorOf(focus)):
                return False
            if on_map:  # over the map of the relations, which changes nothing: no panel takes these keys
                return None
            tab = window.board.owner_of(focus)
            return tab.host_id() if tab is not None and hasattr(tab, "host_id") else None
        except RuntimeError:
            return False

    def show_dashboard(self, key: str) -> None:
        """The panels window on its dashboard when it holds the panel of ``key``: a layout session begins on it,
        and its rows are not under the map of the relations."""
        window = self._panels_window
        try:
            if window is not None and self._home.get(key) is window:
                window.show_session()
        except RuntimeError:
            pass

    def raise_panel(self, key: str, by_user: bool = False) -> None:
        """The panel of ``key`` in view, with ``key`` open in it; a panel of QGIS in front of the others, the panels
        window shown: in front, with the focus, only when the user asked for it (``by_user``: a click on its
        chip); not when a section is opened by the agent, a session, a project."""
        panel = self._home.get(key)
        if panel is None:
            return
        try:
            panel.open(key)
            if by_user and panel is self._panels_window:
                panel.show_tab("dashboard")  # asked for: not left under the map of the relations
            if self._hidden_with_dock:
                return  # the dock is closed: its panels come back with it, this one with ``key`` open
            if panel is self._panels_window:
                # Shown when it was not, without the focus nor its columns sized again: a section opened by the
                # agent, a session or a project does not take the window from where the user has it.
                self._show_window(front=by_user)
                return
            panel.show()
            panel.raise_()
        except RuntimeError:
            pass

    def _style(self, panel: Any) -> None:
        """The style sheet of the dock, on the contents of the panel (they bear the same name)."""
        contents = getattr(self._dock, CONTENTS_NAME, None)
        holder = panel.widget()
        if contents is None or holder is None:
            return
        sheet = contents.styleSheet()
        if holder.styleSheet() != sheet:
            holder.setStyleSheet(sheet)

    # --- events -------------------------------------------------------------------

    def _on_event(self, watched: Any, event: Any) -> bool:
        """True when the event was taken here (the chip of a section apart dragged over the dock)."""
        from qgis.PyQt.QtCore import QEvent
        from qgis.PyQt.QtWidgets import QAbstractButton
        try:
            kind = event.type()
            if kind == QEvent.Type.WindowActivate and watched in self._panels:
                modules = getattr(self._dock, "_fm_modules", None)
                if modules is not None:
                    modules.section_opened(watched.current())
            presses = (QEvent.Type.MouseButtonPress, QEvent.Type.NonClientAreaMouseButtonPress)
            if kind in presses or kind in (QEvent.Type.MouseButtonRelease, QEvent.Type.NonClientAreaMouseButtonRelease):
                holder = watched if (watched is self._dock or watched in self._panels) else None
                if holder is None and isinstance(watched, QAbstractButton):  # its float button
                    parent = watched.parentWidget()
                    while parent is not None and holder is None:
                        holder = parent if (parent is self._dock or parent in self._panels) else None
                        parent = parent.parentWidget()
                if holder is not None:  # its title: a drag, or floating, may start
                    self._on_mouse(kind in presses, holder)
                return False
            if watched is getattr(self._dock, CONTENTS_NAME, None):
                if kind == QEvent.Type.StyleChange:
                    for panel in self._panels:
                        self._style(panel)
                    self._style_window()
            elif watched is not self._dock:
                return False
            elif kind == QEvent.Type.Close:
                self._on_dock_closed()  # the close event itself: the dock may not say that it closes
            elif kind == QEvent.Type.Show and self._hidden_with_dock:
                self._hidden_with_dock = False
                for panel in self._panels:
                    self._offer(panel, True)
                    panel.show()
                if self._panels_window is not None:
                    self._show_window()
            elif kind in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop):
                key = self._dragged_section(event)
                if key is None or key not in self._home:
                    return False
                event.acceptProposedAction()
                if kind == QEvent.Type.Drop:
                    self.attach(key)
                return True
        except RuntimeError:
            pass
        return False

    @staticmethod
    def _dragged_section(event: Any) -> Optional[str]:
        from ..widgets.section_rail import SECTION_MIME
        mime = event.mimeData()
        if mime is None or not mime.hasFormat(SECTION_MIME):
            return None
        return bytes(mime.data(SECTION_MIME)).decode("utf-8")

    def _on_dock_closed(self) -> None:
        """The dock is closed: the panels of its sections go with it, and come back when it is shown again. They
        are hidden, not closed: a panel the user closes brings its sections back. A panel made while the dock is
        closed (a section turned on again) waits for it too. Their entries of View > Panels are off meanwhile: a
        panel shown with the dock closed would work on a dock whose layer chooser was emptied, whose agent stopped
        and whose map tools were given back (closeEvent); the classic dock could not be used in that state."""
        self._hidden_with_dock = True
        for panel in self._panels:
            try:
                panel.hide()
            except RuntimeError:
                continue
            self._offer(panel, False)
        if self._panels_window is not None:  # the panels window too, for the same reasons
            self._keep_window_place()
            try:
                self._panels_window.hide()
            except RuntimeError:
                pass

    @staticmethod
    def _offer(panel: Any, offered: bool) -> None:
        """The entry of ``panel`` in View > Panels can be used (the dock is open) or not."""
        try:
            panel.toggleViewAction().setEnabled(offered)
        except RuntimeError:  # the panel went away
            pass

    def _on_dock_destroyed(self, *_args: Any) -> None:
        """The dock went without the plugin unloading it: its panels would stay in QGIS with nothing behind them."""
        self._closing = True
        panels, self._panels, self._home = list(self._panels), [], {}
        for panel in panels:
            self._forget(panel)
        self._drop_window()

    def _on_panel_closed(self, panel: Any) -> None:
        if self._closing or panel not in self._panels:
            return
        self._note_leaving(panel)  # still in its column: Qt hides it once its close event is over
        from qgis.PyQt.QtCore import QTimer
        QTimer.singleShot(0, lambda: self._attach_closed(panel))  # after the close event of the panel is over

    def _attach_closed(self, panel: Any) -> None:
        """The user closed ``panel``: its sections come back. Not when QGIS itself is closing (a floating panel is
        closed with its windows): they stay apart for the next time."""
        try:
            window = self._main_window()
            if self._closing or window is None or not window.isVisible() or panel not in self._panels:
                return
            members = list(panel.members)
        except RuntimeError:
            return
        for key in members:
            self.attach(key)

    def _on_panel_visible(self, panel: Any, visible: bool) -> None:
        """``panel`` comes in view (shown, or its tab selected): the page of its open section, when it tells that
        it is shown (AGENT: an offer waiting in its thread is seen then), says so, once Qt has laid the tabs out."""
        if not visible or panel not in self._panels or self._closing:
            return
        from qgis.PyQt.QtCore import QTimer

        def tell() -> None:
            try:
                key = panel.current() if panel in self._panels else None
                sections = self._sections()
                shown = getattr(panel.page(key), "shown", None) if key is not None else None
                if shown is not None and hasattr(shown, "emit") and sections is not None and sections.is_open(key):
                    shown.emit()
            except (RuntimeError, TypeError):  # the page went away
                pass
        QTimer.singleShot(0, tell)

    def _drag_running(self) -> bool:
        """The chip of a section is being dragged, from a rail of the dock or of a panel."""
        rails = getattr(self._dock, "_fm_rails", None)
        return any(bool(getattr(rail, "_dragging", False)) for rail in rails) if isinstance(rails, list) else False

    def _on_bottom_changed(self, index: int) -> None:
        """Something opened a section that is apart (a script, the agent): its panel comes forward instead."""
        try:
            page = self._dock.toolBox_tabTools.widget(index)
            for key in BOTTOM:
                if key in self._home and page is self._page(key):
                    sections = self._sections()
                    self._dock.toolBox_tabTools.setCurrentWidget(sections._nothing)
                    self.raise_panel(key)
                    opener = getattr(sections, "_open_alone", None)
                    if callable(opener):
                        opener()  # what was open in the dock was folded for it: the dock keeps one section open
                    return
        except (RuntimeError, AttributeError):
            pass

    def _on_reordered(self, panel: Any, order: Sequence[str]) -> None:
        """The chips of a panel were dragged into another order: its sections follow, its name too (that of the
        first one), and the order is kept."""
        try:
            before = persistent([panel.members])
            panel.set_order(order)
            panel.retitle()
            after = persistent([panel.members])
        except RuntimeError:
            return
        self._remember(with_order(_saved(), panel.members) if after != before else None)
        if getattr(self._dock, "_fm_layout_editor", None) is not None:
            return  # The project layout keeps the interleaved order of native and custom tabs.
        modules = getattr(self._dock, "_fm_modules", None)
        if modules is not None:
            modules.reorder(order)

    def _waits(self, key: str) -> bool:
        """A chip of the duo whose layout is edited stays where it is, dragged from a rail of the dock or of a panel
        apart (``DuoView._waits``), and says so."""
        editor = getattr(self._dock, "_fm_layout_editor", None)
        edited = getattr(editor, "edited_duo", None)
        if not callable(edited) or key not in edited():
            return False
        from qgis.PyQt.QtCore import QCoreApplication
        from ...infrastructure.feedback import show_warning
        show_warning(QCoreApplication.translate("DockChrome", "Finish editing the layout to move the tabs."))
        return True

    def _on_dropped_out(self, key: str, place: Any) -> None:
        """A chip was dropped where no rail and no panel took it: its section gets a new panel there. Not within
        the dock or the panel it was dragged from: a drop that missed the rail changes nothing. Not a chip of the
        duo being edited (``_waits``), which says so only when the drop would have moved it."""
        try:
            dock = self._dock
            home = self._home.get(key)
            if self._holds(home or dock, place):
                return
            target = next((panel for panel in self._panels if panel is not home and self._holds(panel, place)), None)
            back = target is None and home is not None and self._holds(dock, place)
            if target is None and not back and home is not None and len(home.members) < 2:
                return  # alone in its panel already
        except RuntimeError:
            return
        if self._waits(key):
            return
        try:
            if target is not None:
                self.move(key, target)  # on another panel, where nothing took the drop: it joins it all the same
                return
            if back:
                self.attach(key)  # on the dock: it comes back
                return
        except RuntimeError:
            return
        self.detach(key, place=place)

    @staticmethod
    def _holds(widget: Any, place: Any) -> bool:
        """``place`` of the screen is on ``widget``, where it shows: behind the tab of another panel it shows
        nowhere, though Qt calls it visible. (Not its visible region: Qt takes its opaque children out of it.)"""
        from qgis.PyQt.QtWidgets import QApplication
        if not widget.isVisible():
            return False
        at = QApplication.widgetAt(place)
        return at is not None and (at is widget or widget.isAncestorOf(at))

    # --- the menu of a section --------------------------------------------------------

    def _on_chip_menu(self, key: str, place: Any) -> None:
        """A right click on the chip of a section, in a rail of the dock."""
        self._popup(key, self._dock, place)

    def _on_tab_menu(self, keys: Sequence[str], folds: Sequence[Any], place: Any) -> None:
        """A right click on the tab of a duo: a submenu for each of its panels, then what folds them."""
        from qgis.PyQt.QtWidgets import QMenu
        try:
            menu = QMenu(self._dock)
            for key in keys:
                part = self.build_menu(key, menu)
                if part is not None:
                    section = REGISTRY.get(key)
                    part.setTitle((section.title if section is not None else key).replace("&", "&&"))
                    part.menuAction().setObjectName("action_tab_panel_" + key)
                    menu.addMenu(part)
            if folds:
                menu.addSeparator()
            for text, run, able in folds:
                action = menu.addAction(text.replace("&", "&&"))
                action.setObjectName("action_tab_fold")
                action.setEnabled(bool(able))
                action.triggered.connect(lambda _checked=False, call=run: call())
            menu.aboutToHide.connect(menu.deleteLater)
            from ..widgets.bubble_menu import CURSOR, bubble
            bubble(menu, CURSOR)
            menu.popup(place)
        except RuntimeError:
            pass

    def _on_tab_out(self, upper: str, lower: str) -> None:
        """The upper panel of a tab left the dock for a panel of its own: the lower one goes under it, in its own, so
        that both stay in view as they were."""
        home = self._home.get(upper)
        if home is None or lower in self._home or not self.can_detach(lower):
            return
        try:
            self.detach(lower, place=home.mapToGlobal(home.rect().bottomLeft()))
        except RuntimeError:
            pass

    @staticmethod
    def _panel_command_possible(command: str, key: str, modules: Any, editor: Any) -> bool:
        """Whether a command of the chip of a custom panel can succeed now (it is shown greyed otherwise)."""
        from ...core.modules import model
        panels = modules.modules()
        if command == "rename":
            # What a double click on its tab refuses (``rename_from_tab``): a panel with no page here, or gone
            tab = getattr(modules, "tab", None)
            module_id = key[len("module_"):]
            return (tab is None or tab(module_id) is not None) and any(panel["id"] == module_id for panel in panels)
        if command == "duplicate":
            return len(panels) < model.MAX_MODULES
        if command == "delete" and editor is not None and editor.editing:
            # A panel that filters is unfiltered first, which waits for the end of the session.
            return not any(panel["id"] == key[len("module_"):] and panel.get("applied") for panel in panels)
        return True

    def build_menu(self, key: str, parent: Any) -> Any:
        """The menu of the section ``key`` (on its chip, on the title of its panel): separate, group, merge. None
        when it would be empty."""
        from qgis.PyQt.QtWidgets import QMenu
        editor = getattr(self._dock, "_fm_layout_editor", None)
        windowed = self.windowed() if callable(getattr(self, "windowed", None)) else ()
        entries = [(command, name) for command, name in menu_entries(key, self.groups(), self._present(), windowed)
                   if command not in ("detach", "group", "window") or key in self._home or self.can_detach(key)]
        section = REGISTRY.get(key)
        modules = getattr(self._dock, "_fm_modules", None)
        # A custom panel always has « Role ▸ », which took the place of « Move to the top / bottom » (lot 3)
        custom = section is not None and section.custom and modules is not None
        if not entries and not custom and not (editor is not None and (key in editor.hosts or key == "exploring")):
            return None
        texts = {
            "detach": lambda name: _tr("Open {} in its own panel").format(TITLES[name]),
            "detach_all": lambda name: _tr("Take every section out of FilterMate"),
            "group": lambda name: _tr("Group with {}").format(panel_title(self._home[name].members)),
            "attach": lambda name: (_tr("Bring back to the dock") if name in windowed
                                    else _tr("Merge {} back into FilterMate").format(TITLES[name])),
            "attach_all": lambda name: _tr("Merge every section back into FilterMate"),
            "window": lambda name: _tr("Open in the panels window"),
            "window_all": lambda name: _tr("Open all panels in the panels window"),
        }
        runs = {
            "detach": self.detach, "detach_all": lambda _name: self.detach_all(),
            "group": lambda name: self.group(key, name), "attach": self.attach,
            "attach_all": lambda _name: self.attach_all(),
            "window": lambda name: self.to_window(name), "window_all": lambda _name: self.all_to_window(),
        }
        if section is not None and section.custom:
            from ..controllers.modules_controller import menu_label
            commands = []
            if modules is not None and not (editor is not None and editor.offers_panel_menu(key)):
                # The bar of its session cannot offer them now: they stay here, as before that bar. A copy
                # is edited in its own session, so not where none can be had.
                copies = editor is None or editor.editing
                commands += ["rename", "duplicate", "delete"] if copies else ["rename", "delete"]
                entries += [(command, key) for command in commands]
            elif modules is not None:
                # Renaming a panel was a double click on its tab alone (22/12/2026, « Autour »): not found by whoever
                # right clicks the tab, so it is in this menu too (23/12/2026), the same form. Not in the session of
                # the panel itself, whose bar has it.
                if not (editor is not None and editor.is_editing(key)):
                    commands.append("rename")
                    entries.append(("rename", key))
                # Deleting a panel is one right click away, as moving it (16/12/2026): only in the menu of the bar
                # of its session, it was not found. Asked to confirm, as from that bar.
                commands.append("delete")
                entries.append(("delete", key))
            if modules is not None and modules.split_proposal(key[len("module_"):]) is not None:
                # A panel of many widgets: the split proposed for it, asked before it is made.
                commands.append("split")
                entries.append(("split", key))
            for command in commands:
                texts[command] = lambda _name, cmd=command: menu_label(cmd, section.stack)
                runs[command] = lambda name, cmd=command: modules.menu_command(name[len("module_"):], cmd)
        from qgis.PyQt.QtCore import QCoreApplication
        menu = QMenu(parent)
        # Not in its own session, whose bar has them; but in the session of every panel, whose bar has no menu of a
        # panel, they stay here as the commands of the panel do (review of lot 3)
        if section is not None and section.custom and modules is not None and not (
                editor is not None and editor.is_editing(key) and editor.offers_panel_menu(key)):
            # First, what a panel of widgets is most often wanted for: its role, and where it opens, above FILTERING
            # among others (lot 3 of the proposal of 21/12/2026)
            role_entry = modules.fill_roles(menu, key[len("module_"):])
            placed = modules.fill_placement(menu, key[len("module_"):])
            # Then its icon, out of its own session too (« Autour », 22/12/2026): the grid of the bar of its session
            pictures = modules.fill_icon(menu, key[len("module_"):],
                                         root=parent if isinstance(parent, QMenu) else None)
            if pictures is not None:
                pictures.menuAction().setObjectName("action_panel_icon")
            if role_entry is not None or placed is not None or pictures is not None:
                menu.addSeparator()
        if editor is not None and (key in editor.hosts or key == "exploring"):
            if editor.is_editing(key):
                for label, name, callback in (("Done", "done", editor.finish),
                                              ("Discard", "discard", lambda: editor.abandon(confirm=True))):
                    action = menu.addAction(QCoreApplication.translate("LayoutEditor", label))
                    action.setObjectName("action_section_edit_" + name)
                    if name == "discard":
                        action.setEnabled(editor.can_discard())  # greyed during an operation, as on the bar
                        action.setToolTip(editor.discard_refusal() or action.text())  # and says why (M8)
                        menu.setToolTipsVisible(True)
                    action.triggered.connect(lambda _checked=False, run=callback: run())
            else:
                action = menu.addAction(_tr("Edit panel layout…"))
                action.setObjectName("action_section_edit_layout")
                action.triggered.connect(lambda _checked=False: editor.begin_panel(key))
                if custom:  # the two ways to change a panel, one under the other: by hand, or asked
                    _add_ask_agent(menu, key, modules)
            menu.addSeparator()
        elif custom and _add_ask_agent(menu, key, modules) is not None:
            menu.addSeparator()
        if editor is not None and key == "exploring":
            from ..controllers.exploring_tool_choice import menu_title
            tools_action = menu.addAction(menu_title())
            tools_action.setObjectName("action_section_exploring_tools")
            tools_action.triggered.connect(lambda _checked=False: editor.show_exploring_tools())
            native = getattr(self._dock, "_fm_native", None)
            if native is not None:
                native.add_to_menu(menu)
            direct = self._add_direct(menu, modules)
            engine = next((action for action in menu.actions() if action.objectName() == "action_exploring_engine"),
                          None)
            if direct is not None and engine is not None:  # after « Follow the active layer », as in the mockup
                menu.removeAction(direct)
                menu.insertAction(engine, direct)
            menu.addSeparator()
        elif key == "filtering" and self._add_direct(menu, modules):
            menu.addSeparator()
        parts = {"detach": 0, "group": 0, "window": 0, "attach": 1, "detach_all": 2, "window_all": 2, "attach_all": 2,
                 "rename": 3, "duplicate": 3, "delete": 3, "split": 3}
        before = None
        for command, name in entries:
            if before is not None and parts[command] != before:
                menu.addSeparator()
            action = menu.addAction(texts[command](name))
            action.setObjectName(f"action_section_{command}" + (f"_{name}" if command == "group" else ""))
            if parts[command] == 3:
                action.setEnabled(modules is not None and self._panel_command_possible(command, name, modules, editor))
            action.triggered.connect(lambda _checked=False, run=runs[command], name=name: run(name))
            before = parts[command]
        if section is not None and section.custom and modules is not None:
            mates = menu.addMenu(QCoreApplication.translate("Modules", "Duo with"))
            mates.menuAction().setObjectName("action_section_mates")
            modules.fill_mates(mates, key[len("module_"):])
            # The options of a duo, as the mockup lists them: what it opens with, then whether a choice filters at once
            modules.fill_direct(menu, key[len("module_"):])
            twins = getattr(modules, "twins", None)
            if twins is not None:  # « Merge with “…” », while a panel of its title stands in its stack
                twins.fill_menu(menu, key[len("module_"):])
        _add_jumps(self, menu, key)
        return menu

    def _add_direct(self, menu: Any, modules: Any) -> Any:
        """« Filter directly » in the menu of EXPLORING or of FILTERING, with the row of tabs (where it acts): the option
        of the whole dock, the one of the panels too (``ModulesController.fill_direct``). The entry, or None."""
        native = getattr(self._dock, "_fm_native", None)
        if modules is None or native is None or not native.cards:
            return None
        return modules.fill_direct(menu)

    def _popup(self, key: str, parent: Any, place: Any) -> None:
        """The menu of ``key`` at ``place`` of the screen; never modal: the headless checks reach this path."""
        try:
            menu = self.build_menu(key, parent)
            if menu is not None:
                menu.aboutToHide.connect(menu.deleteLater)
                from ..widgets.bubble_menu import CURSOR, bubble
                bubble(menu, CURSOR)  # the bubble of the menus of FilterMate
                menu.popup(place)
        except RuntimeError:
            pass

    def _show_panel_menu(self, panel: Any, pos: Any) -> None:
        """A right click on the title of a panel (not in its contents, which have their own menus): the menu of its
        open section."""
        try:
            holder = panel.widget()
            if (holder is not None and holder.geometry().contains(pos)) or panel.current() is None:
                return
            self._popup(panel.current(), panel, panel.mapToGlobal(pos))
        except RuntimeError:
            pass


def install_section_panels(dock: Any) -> Optional[SectionPanels]:
    """``dock._fm_panels``: its sections can go to panels. None when the dock has no sections to move."""
    if getattr(dock, "_fm_sections", None) is None:
        return None
    try:
        dock._fm_panels = SectionPanels(dock)
        return dock._fm_panels
    except Exception:
        logger.exception("The sections cannot be shown in their own panels")
        return None


def _add_ask_agent(menu: Any, key: str, modules: Any) -> Any:
    """« Ask the agent about “…” » in the menu of a custom panel (26/12/2026): AGENT opens with the panel named in the
    request, its title for the user and its id for the agent, and the user types what they want. None, and no entry,
    in a dock without AGENT or while a layout is edited (ModulesController.asks_agent)."""
    label = getattr(modules, "ask_label", None)
    text = label(key[len("module_"):]) if callable(label) else ""
    if not isinstance(text, str) or not text:
        return None
    action = menu.addAction(text)
    action.setObjectName("action_section_ask_agent")
    action.triggered.connect(lambda _checked=False: modules.ask_agent(key[len("module_"):]))
    return action


def _add_jumps(panels: Any, menu: Any, key: str) -> None:
    """A panel taller than its view: « Go to », each of its widgets (ui/widgets/scroll_cues.py), as the right click
    on its scroll bar."""
    finder = getattr(panels, "_page", None)
    page = finder(key) if callable(finder) else None
    if page is None or not callable(getattr(page, "jump_rows", None)) or not page.isVisible():
        return
    from ..widgets.scroll_cues import ScrollCues, cue_area
    area = cue_area(page)
    if area is None or area.verticalScrollBar().maximum() <= area.verticalScrollBar().minimum():
        return
    if not menu.isEmpty():
        menu.addSeparator()
    jumps = menu.addMenu(_tr("Go to"))
    jumps.menuAction().setObjectName("action_section_go_to")
    ScrollCues.attach(area).fill(jumps)
