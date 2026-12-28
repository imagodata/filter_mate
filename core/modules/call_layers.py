# -*- coding: utf-8 -*-
"""The layers a call of the agent on the custom panels would filter without naming them. Independent of QGIS and Qt.

While « Filter directly » is on, a widget the agent changes, removes or gives to another panel asks the pass of its
panel at the end of the turn (``ModulesController.ask_moved``), and ticking the option asks that of every panel that
waits: the layers written are in the panels, not in the arguments. The policy reads them here to refuse the call when
one of them is protected from the agent (``core/agent/permissions.PANEL_PASSES``). What only shows at the pass (a layer
linked to a choice, a bar clicked and not applied yet) is refused there (``adapters/modules/panel_pass.py``).
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Mapping, Sequence

from . import duos, model, row_look, split
from .apply_plan import follows, plan, settings
from .errors import WidgetError
from .shared_choice import lists
from .similar_objects import SIMILAR_OBJECTS
from .spatial import CUSTOM, SPATIAL


def chooses(arguments: Mapping[str, Any]) -> bool:
    """Whether create_widget or set_widget is given a choice with its widget, which filters at once: the expression of
    a list, or of a spatial filter that chooses by one. Without that mode, the expression of a spatial filter only
    names its features."""
    options = arguments.get("options")
    return (isinstance(options, dict) and bool(str(options.get("expression") or "").strip())
            and (arguments.get("kind") != SPATIAL or options.get("mode") == CUSTOM))


def filtered(modules: Sequence[Dict[str, Any]], direct: bool, name: str, arguments: Mapping[str, Any]) -> List[str]:
    """The ids of the layers the passes asked by the call ``name`` with ``arguments`` would write, or that it takes the
    filter of a panel off. Empty for a call that asks none (a title, a number, a panel that waits for Filter), and for
    one the tool refuses (no such panel, no such widget).

    Args:
        modules: The panels of the project.
        direct: « Filter directly » of the dock (``store.direct``).
    """
    if name in ("create_module", "set_module"):
        if direct or arguments.get("auto") is not True:
            return []
        return _written(*(module for module in modules if module.get("applied_settings", _empty(module)) != settings(module)))
    module = _panel(modules, name, arguments)
    if module is None:
        return []
    if name == "remove_module":  # its Unfilter, whatever the option says
        return list(module.get("applied") or {})
    if not direct:
        return []
    mate = duos.both_ways(model.duos(modules)).get(module["id"])
    beside = [other for other in modules if other["id"] == mate]
    if name == "set_widget":
        module = _remade(module, arguments)
        if _moves_nearby(module, arguments):
            return _nearby(module, *beside)
    applied = _applied_by(module, name, arguments, room=model.MAX_MODULES - len(modules))
    return [] if applied is None else _written(
        applied, *(other for other in beside if follows(other["rows"], applied["rows"])))


def _empty(module) -> str:
    return settings(dict(module, rows=[]))


def _written(*modules) -> List[str]:
    return list(dict.fromkeys(layer for module in modules for layer in plan(module, json.dumps, json.dumps).layers))


def _panel(modules, name, arguments):
    """The panel a call changes, found as its tool finds it (``ModuleTools._panel``); None for none."""
    if name in ("set_widget", "remove_widget"):
        given = arguments.get("widget_id")
        return next((module for module in modules if any(row["id"] == given for row in module["rows"])), None)
    given = arguments.get("module_id", arguments.get("module", ""))
    return (next((module for module in modules if module["id"] == given), None)
            or next((module for module in modules
                     if module["title"].casefold() == str(given).strip().casefold()), None))


def _without(module, widget_ids):
    return dict(module, rows=[row for row in module["rows"] if row["id"] not in widget_ids])


def _applied_by(module, name, arguments, room):
    """The panel its pass applies after the call; None when the call changes nothing of what it applies: only then is
    no pass asked (``ask_moved``). The panels of a split filter together what the one split did."""
    if name == "set_widget":
        return module if _remade_applies(module, arguments) else None
    if name == "remove_widget":
        after = _without(module, {arguments.get("widget_id")})
        return after if settings(after) not in (settings(module), module.get("applied_settings")) else None
    try:
        parts = arguments.get("parts")
        found = split.proposal(module, room=room) if parts is None else split.chosen(module, parts)
    except model.ModuleError:
        return None  # refused by the tool
    gone = {row_id for part in found.parts[1:] for row_id in part.rows} if found is not None else ()
    return module if settings(_without(module, gone)) != settings(module) else None


def _remade_applies(module, arguments) -> bool:
    """set_widget: whether the widget filters, as it was or as it is asked. A title or a look alone changes nothing,
    but the place of one spatial filter among others: they apply in the order shown."""
    given = {key: value for key, value in arguments.items() if key != "widget_id"}
    try:
        options, place = row_look.place_of(given.get("options"))
    except WidgetError:
        return False  # refused by the tool
    given = {key: value for key, value in dict(given, options=options).items() if value not in (None, "", [], {})}
    if set(given) <= {"title"} or row_look.alone(given):
        moved = place is not None or row_look.CARD in (options or {})
        return moved and len(plan(module, json.dumps, json.dumps).spatial) > 1
    return chooses(arguments) or settings(_without(module, {arguments.get("widget_id")})) != settings(module)


def _remade(module, arguments):
    """The panel with the spatial filter set_widget makes again: it filters its source too unless it is told not to,
    whatever it did before (``rows.create_row``), as soon as it keeps the choice it had."""
    old = next(row for row in module["rows"] if row["id"] == arguments.get("widget_id"))
    if old.get("kind") != SPATIAL or arguments.get("kind") != SPATIAL or not _same_layer(old, arguments):
        return module
    options = arguments.get("options")
    again = dict(old, filter_source=not (isinstance(options, dict) and options.get("filter_source") is False))
    return dict(module, rows=[again if row is old else row for row in module["rows"]])


def _same_layer(row, arguments) -> bool:
    return arguments.get("layer") in (row.get("layer_id"), row.get("layer_name"))


def _moves_nearby(module, arguments) -> bool:
    """Whether set_widget changes the distance of « Keep nearby » or its photo, or takes it off
    (``ModulesController.save_widget``): a title or a look alone leaves it, and so does a widget made again without a
    word of it."""
    old = next(row for row in module["rows"] if row["id"] == arguments.get("widget_id"))
    before = old.get("near") if old.get("kind") == SIMILAR_OBJECTS else 0
    options = arguments.get("options")
    if not arguments.get("kind") or not arguments.get("layer"):
        return False  # its title, its look, or a call the tool refuses
    if arguments["kind"] != SIMILAR_OBJECTS:
        return bool(before)
    same = _same_layer(old, arguments)
    near = (options if isinstance(options, dict) else {}).get("near", before if same else 0)
    return (near or 0) != (before or 0) or bool(near) and not same


def _nearby(*panels) -> List[str]:
    """The layers the panels of a duo filter once « Keep nearby » chose in each of their layers, right after the call
    (``PanelActions.near``): in the spatial filter that starts from a layer when there is one, else on the layer itself.
    Taken off, it takes back what it chose in the same ones."""
    starts, chosen = set(), []
    for panel in panels:
        rows = []
        for row in panel["rows"]:
            if (row.get("kind") == SPATIAL and row.get("on", True) and row.get("mode") != CUSTOM and row.get("key")
                    and not lists(row, panel["rows"])):
                starts.add(row["layer_id"])
                row = dict(row, chosen=row.get("chosen") or [0])
            rows.append(row)
        chosen.append(dict(panel, rows=rows))
    return list(dict.fromkeys([row["layer_id"] for panel in panels for row in panel["rows"]
                               if row.get("layer_id") and row.get("kind") != SIMILAR_OBJECTS
                               and row["layer_id"] not in starts] + _written(*chosen)))
