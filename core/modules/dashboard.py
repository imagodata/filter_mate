"""The dashboard of AGENT (5.1) as a custom panel, without QGIS: what a project of then opens with.

Until 2026-12-13 the agent kept widgets of its own in the project (``FilterMateAgent/widgets``), drawn under the chat,
each applying its conditions to its layer at once. They are the rows of a panel now: one panel holds them all, that
applies each choice by itself (``auto``), and holds on their layers what they applied there (``applied``), so that it
reads as applied and its next pass takes their conditions out before it writes its own (no condition twice).
"""
import json
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from . import model
from .apply_plan import settings
from .cross import fingerprint


def stamp(widgets: Sequence[Mapping[str, Any]]) -> str:
    """What marks the panel made of ``widgets`` (its ``dashboard``): they themselves, as the project kept them."""
    return fingerprint(json.dumps(list(widgets), ensure_ascii=False, sort_keys=True))


def converted_already(modules: Sequence[Mapping[str, Any]], widgets: Sequence[Mapping[str, Any]]) -> bool:
    """Whether a panel of ``modules`` was made of ``widgets`` already, used since or not: the conversion ran and these
    widgets came back in the project (a copy of the project from before, a version that writes them again). Only the
    panel the conversion marked: one made by hand or by the agent with the same widgets is another, and the dashboard
    still becomes a panel (its choices, and the conditions it holds on its layers, are not lost)."""
    wanted = stamp(widgets)
    return any(module.get("dashboard") == wanted for module in modules)


def dashboard_panel(modules: Sequence[Dict[str, Any]], widgets: Sequence[Dict[str, Any]], title: str,
                    applied: Mapping[str, Mapping[str, Any]], read: Sequence[Mapping[str, Any]] = (),
                    retired: Iterable[str] = ()) -> Optional[Dict[str, Any]]:
    """The panel the widgets of a dashboard become; None when ``modules`` hold it already.

    Args:
        modules: The custom panels of the project.
        widgets: The widgets of the dashboard (``core.agent.widgets.parse``), each with what it applies now: a range
            and its bounds, values and those ticked, a chart and the choice it filters with (``applied_pick``).
        title: The title of the panel.
        applied: What the widgets hold on their layers, by layer id, as a pass of a panel records it (``print``,
            ``conditions``, ``base``): the panel holds it from now on.
        read: The widgets as the project kept them, before what their layers say changed them (``stamp``);
            ``widgets`` when not given.
        retired: The ids no new panel takes (``model.make_module``).

    Returns:
        The panel, last of the project, applying by itself, its criteria those applied (nothing left to apply), marked
        as made of these widgets (``dashboard``).

    Raises:
        model.ModuleError: The project holds as many panels as it may (``model.MAX_MODULES``).
    """
    read = read or widgets
    if converted_already(modules, read):  # before the limit: a full project may hold it already
        return None
    module = model.make_module(modules, title, auto=True, retired=retired)
    rows: List[Dict[str, Any]] = []
    for widget in widgets:
        row = model._copy(widget)
        row["id"] = model.new_row_id(dict(module, rows=rows))
        rows.append(row)
    module = dict(module, rows=rows, applied=model._copy(dict(applied)), dashboard=stamp(read))
    module = model.with_module([], module)[0]
    module["applied_settings"] = settings(module)
    return module
