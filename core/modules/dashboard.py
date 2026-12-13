"""The dashboard of AGENT (5.1) as a custom panel, without QGIS: what a project of then opens with.

Until 2026-12-13 the agent kept widgets of its own in the project (``FilterMateAgent/widgets``), drawn under the chat,
each applying its conditions to its layer at once. They are the rows of a panel now: one panel holds them all, that
applies each choice by itself (``auto``), and holds on their layers what they applied there (``applied``), so that it
reads as applied and its next pass takes their conditions out before it writes its own (no condition twice).
"""
from typing import Any, Dict, List, Mapping, Optional, Sequence

from . import model
from .apply_plan import settings

# What a row is, whatever was chosen or applied since, or how it is shown: a panel converted before, used since, is
# still the one these widgets make.
_CHOSEN = ("id", "on", "low", "high", "chosen", "applied_pick", "title", "show_title", "collapsed", "icon")


def _definition(row: Mapping[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in row.items() if key not in _CHOSEN}


def converted_already(modules: Sequence[Mapping[str, Any]], rows: Sequence[Mapping[str, Any]]) -> bool:
    """Whether a panel of ``modules`` holds ``rows`` already, in that order: the conversion ran and its entry stayed
    (a project saved by a version that does not convert, then opened again). Only a panel that applies by itself, as
    the conversion makes it: one made by hand with the same widgets is another, and the dashboard still becomes a
    panel (its choices, and the conditions it holds on its layers, are not lost)."""
    wanted = [_definition(row) for row in rows]
    return any(module.get("auto") and [_definition(row) for row in module.get("rows", [])] == wanted
               for module in modules)


def dashboard_panel(modules: Sequence[Dict[str, Any]], widgets: Sequence[Dict[str, Any]], title: str,
                    applied: Mapping[str, Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """The panel the widgets of a dashboard become; None when ``modules`` hold it already.

    Args:
        modules: The custom panels of the project.
        widgets: The widgets of the dashboard (``core.agent.widgets.parse``), each with what it applies now: a range
            and its bounds, values and those ticked, a chart and the choice it filters with (``applied_pick``).
        title: The title of the panel.
        applied: What the widgets hold on their layers, by layer id, as a pass of a panel records it (``print``,
            ``conditions``, ``base``): the panel holds it from now on.

    Returns:
        The panel, last of the project, applying by itself, its criteria those applied (nothing left to apply).

    Raises:
        model.ModuleError: The project holds as many panels as it may (``model.MAX_MODULES``).
    """
    if converted_already(modules, widgets):  # before the limit: a full project may hold it already
        return None
    module = model.make_module(modules, title, auto=True)
    rows: List[Dict[str, Any]] = []
    for widget in widgets:
        row = model._copy(widget)
        row["id"] = model.new_row_id(dict(module, rows=rows))
        rows.append(row)
    module = dict(module, rows=rows, applied=model._copy(dict(applied)))
    module = model.with_module([], module)[0]
    module["applied_settings"] = settings(module)
    return module
