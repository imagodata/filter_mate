# -*- coding: utf-8 -*-
"""What a turn of the agent did to the custom panels, told from what the user did to them meanwhile.

The dock stays alive between two calls of a turn: the user can make a panel, add a widget to another one, merge two of
them. The Undo of the turn takes back what its calls did (``adapters/agent/turn_effects.py``), not that. What counts for
the turn all the same is what a pass of a panel writes, and what the user clicks in a panel (a choice, a section
unfolded): the Undo gives the layers of the turn their filters back, and the panels then say again what these layers
hold. Independent of QGIS and Qt.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from . import choosers, kinds, model, panel_layout, twins
from .errors import WidgetError
from .spatial import SPATIAL

Panel = Dict[str, Any]
Row = Dict[str, Any]
Change = Tuple[Optional[Panel], Optional[Panel]]  # a panel before and after, None: it was not there

# What a pass writes in its panel, what « Filter directly » of the dock writes in each of them, and what a button of its
# margin does: to show it or not, to follow its choice on the map
_WRITTEN = ("applied", "applied_settings", "auto", "margin", "zoom")
# What only shows a widget and is given to it in its form or in a layout session: made, as the widget itself. The rest
# of ``model._SHOWN_KEYS`` is clicked in the widget; what has both ways (the column the results are sorted by, their
# lines) counts as a click
_MADE = ("title", "show_title", "icon", "card", "height")
# What a click writes in a widget, beside its choice (``model.choice_keys``)
_CLICKED = tuple(key for key in model._SHOWN_KEYS if key not in _MADE) + ("applied_pick", "targets", "by_layer")
# The relation and the distance of a spatial filter are set in the band of its panel, its expression is typed in it, and
# several features taken from the map make one of one feature a filter of several; « Shown by » of a list to choose from
# changes its field
_CLICKED_IN = {SPATIAL: ("mode", "settings", "expression"), choosers.PICK: ("field",)}
_LOST, _GAINED = "lost", "gained"


def made(panel: Optional[Panel]) -> Optional[Panel]:
    """``panel`` as it was made: without what a pass, a choice or a click writes in it. None without a panel."""
    if panel is None:
        return None
    return {**{key: value for key, value in panel.items() if key not in _WRITTEN},
            "rows": [dict(_made_row(row), card_view=choosers.own(card)) if card else _made_row(row)
                     for row, card in _views(panel)]}


def linked(panel: Optional[Panel], panels: Sequence[Panel]) -> Optional[Panel]:
    """``panel`` without the link of its duo when it holds no more among ``panels``: the other one is gone, or makes a
    duo with a third one, or with FILTERING. What was done to that other one took it out (``model.settled``,
    ``model.with_duo``)."""
    mate = (panel or {}).get("duo")
    if mate is None:
        return panel
    others = [one for one in panels if one["id"] != panel["id"]]
    if mate == model.FILTERING:  # a panel of the upper stack, that one of the lower stack may have taken
        held = not any(one.get("duo") == panel["id"] for one in others)
    else:
        held = not any(one.get("duo") == mate for one in others) and any(
            one["id"] == mate and one["place"] == "top" and one.get("duo") != model.FILTERING for one in others)
    return panel if held else {key: value for key, value in panel.items() if key != "duo"}


def _views(panel: Panel) -> List[Tuple[Row, Optional[Row]]]:
    """The widgets of a panel, and for the results of a layer or the card of a feature, one widget that a click shows as
    the other (``choosers.switched``): ``(the results, the card)``. A choice made on the map has a row of its own, that
    no one made (``kinds.hidden``)."""
    found: List[Tuple[Row, Optional[Row]]] = []
    for row in panel["rows"]:
        if row.get("kind") in choosers.CARDS:
            try:
                other = choosers.switched(row)
                found.append((row, other) if row["kind"] == choosers.RESULTS else (other, row))
                continue
            except (WidgetError, KeyError, TypeError):  # not as the plugin writes it: compared as it is
                pass
        if not kinds.hidden(row.get("kind")):
            found.append((row, None))
    return found


def _made_row(row: Row) -> Row:
    clicked = _CLICKED + model.choice_keys(row) + _CLICKED_IN.get(row.get("kind"), ())
    return {key: value for key, value in row.items() if key not in clicked}


def of_the_turn(left: Sequence[Panel], found: Sequence[Panel]) -> Tuple[List[Panel], List[str]]:
    """The panels as the turn has them, once the user had the dock to themselves between two of its calls.

    Args:
        left: The panels as the last of its calls left them.
        found: As they are now.

    Returns:
        ``(panels, theirs)``: the panels ``left``, in their order, each as it is now, or as it was left when the user
        made it otherwise since (one they made is not there, one they removed is); and the ids of those.
    """
    mine, now = ({panel["id"]: panel for panel in panels} for panels in (left, found))
    theirs = [name for name in dict.fromkeys((*mine, *now))
              if made(now.get(name)) != made(linked(mine.get(name), found))]
    return [mine[name] if name in theirs else now[name] for name in mine], theirs


def widgets(panel: Optional[Panel]) -> Counter:
    """The widgets of a panel, each as it is the same one in another panel, whatever its choice and its title
    (``twins.identity``)."""
    return Counter(twins.identity(_made_row(row)) for row, _card in _views(panel or {"rows": ()}))


def moved(before: Optional[Panel], after: Optional[Panel]) -> Counter:
    """The widgets a panel lost and those it gained: ``{(which, widget): count}``. None: the panel was not there."""
    first, then = widgets(before), widgets(after)
    return Counter({(way, name): count for way, those in ((_LOST, first - then), (_GAINED, then - first))
                    for name, count in those.items()})


def gone_elsewhere(before: Optional[Panel], after: Optional[Panel], expected: Sequence[Panel], found: Sequence[Panel]
                   ) -> Counter:
    """The widgets ``before`` has and ``after`` has not, that the panels ``found`` hold as many times as ``expected``:
    the user moved them to another panel, where those they deleted are not. As ``moved`` says them."""
    lost = {(way, name): count for (way, name), count in moved(before, after).items() if way == _LOST}
    if not lost:
        return Counter()
    were, are = (sum((widgets(panel) for panel in panels), Counter()) for panels in (expected, found))
    return Counter({(way, name): count for (way, name), count in lost.items() if are[name] >= were[name]})


def tied(changes: Mapping[str, Change], held: Counter) -> List[str]:
    """The names of the ``changes`` that stay undone, for the widgets ``held`` by the panels left to the user
    (``moved``): one that went from a panel to the other, a split, would be in both or in none. Those tied to one that
    stays stay too. Two panels that both lose the same widget, or both gain it, are not tied: it went from none to the
    other."""
    names: List[str] = []
    waiting = {name: moved(*change) for name, change in changes.items()}
    while True:
        wanted = Counter({(_GAINED if way == _LOST else _LOST, name): count for (way, name), count in held.items()})
        found = [name for name, those in waiting.items() if those & wanted]
        if not found:
            return names
        held = sum((waiting.pop(name) for name in found), held)
        names += found


def put_back(panels: Sequence[Panel], names: Iterable[str]) -> List[Panel]:
    """``panels``, of which ``names`` just came back to what they were and others went, without the links that hold no
    more (``linked``). Kept, one would take the place of a duo the user made meanwhile, or hold for the next panel that
    takes the id of the one gone."""
    names, there = set(names), {panel["id"] for panel in panels} | {None, model.FILTERING}
    return [linked(panel, panels) if panel["id"] in names or panel.get("duo") not in there else panel
            for panel in panels]


def _in_order_of(now: Optional[Panel], left: Optional[Panel], wanted: Optional[Panel]) -> Optional[Panel]:
    """``wanted`` with its widgets in the order ``now`` has them, when ``now`` is ``left`` with its widgets in another
    order and nothing else; None otherwise."""
    if now is None or left is None or wanted is None:
        return None
    by_id = {row["id"]: row for row in left["rows"]}
    order = [row["id"] for row in now["rows"]]
    if set(order) != set(by_id) or order == list(by_id) or not same(now, {**left, "rows": [by_id[n] for n in order]}):
        return None
    rows = {row["id"]: row for row in wanted["rows"]}
    return {**wanted, "rows": [rows[n] for n in panel_layout.among([n for n in order if n in rows], list(rows))]}


def same(one: Optional[Panel], other: Optional[Panel]) -> bool:
    """Whether two panels are one as the user made and set it: ``auto`` is what « Filter directly » of the dock writes
    on each of them."""
    return _own(one) == _own(other)


def _own(panel: Optional[Panel]) -> Optional[Panel]:
    return None if panel is None else {key: value for key, value in panel.items() if key != "auto"}


def taken_back(panels: Sequence[Panel], left: Sequence[Panel], wanted: Sequence[Panel], stayed: Dict[str, str]
               ) -> List[Panel]:
    """``panels``, those of the project now, once what some calls did to them is undone (or done again).

    Args:
        left: The panels as these calls left them (as they were before them, done again).
        wanted: As they were before them (as they left them).
        stayed: ``{id: title}`` of the panels the calls undone before these left to the user; those left here are added.
    """
    now_by, before_by, after_by = ({panel["id"]: panel for panel in those} for those in (panels, left, wanted))
    coming = [*panels, *(panel for name, panel in after_by.items() if name not in before_by)]
    changes: Dict[str, Change] = {}
    held: Counter = Counter()
    for name in dict.fromkeys((*before_by, *after_by)):
        now, before, after = now_by.get(name), before_by.get(name), after_by.get(name)
        if same(before, after):
            continue
        if same(now, after) or same(now, linked(after, coming)):  # already as wanted, by the hand of the user
            held += gone_elsewhere(before, after, left, panels)
        # The widgets only moved by the user since (a layout session): what these calls did otherwise is taken back,
        # their order stays
        elif (name not in stayed and (ordered := _in_order_of(now, linked(before, panels), after)) is not None
              and not same(ordered, now)):
            changes[name] = before, ordered
        # Theirs since a later call, it is before these too, whatever it holds now
        elif now is not None and name in stayed or not same(now, linked(before, panels)):
            held += moved(before, after)
            stayed.setdefault(name, (now or before or after)["title"])
        else:
            changes[name] = before, after
    # A widget that went from a panel to another one (a split) would be in both, or in none, when one of them is the
    # user's, or when they moved it elsewhere: neither is touched
    for name in tied(changes, held):
        before, after = changes.pop(name)
        stayed.setdefault(name, (before or after)["title"])
    result = [changes[panel["id"]][1] if panel["id"] in changes else panel for panel in panels]
    result = [panel for panel in result if panel is not None]
    result += [after for name, (_before, after) in changes.items() if after is not None and name not in now_by]
    # All at once: put at its place one after the other, two panels changed places when another one was gone or still
    # to come
    by_id = {panel["id"]: panel for panel in put_back(result, changes)}
    kept = [name for name in stayed if name not in changes]
    return [by_id[name] for name in panel_layout.back_in_order(
        list(now_by), [(list(before_by), list(after_by))], list(by_id), kept)]
