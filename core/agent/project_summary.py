# -*- coding: utf-8 -*-
"""The state of the project, in a few lines, sent with each request of the user.

It goes in the user's message, after the request: the cached prefix (system prompt, tools, earlier turns)
stays the same, and the model starts from what the project holds now instead of an earlier answer.
It says where the map looks, what each layer is, what links them, and what the user changed since the last answer.
Plain Python: the caller reads the layers, the selections and the map.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

MAX_LAYERS = 30
MAX_FILTER_CHARS = 80
MAX_SELECTIONS = 10
MAX_FIELDS = 40  # of the active layer, in the state sent with a request
MAX_CHANGES = 12
MAX_NAMES = 5
MAX_CRS_CHARS = 80  # of a CRS that has no identifier: its description
# Only a tool of the core is named (core/agent/families.py): the others take a call to use_tools first.
HEADER = "Project when this request was sent (for reference; describe_layer gives the details of a layer):"
CHANGES_HEADER = "Changed in QGIS since your last answer (by the user, or another application):"
LAYERS_HEADER = "Layers, top of the map first (each is drawn over the ones below it):"
# The user set an order of drawing of their own in QGIS (Layer Order panel): the tree no longer says what covers what.
CUSTOM_ORDER_HEADER = ("Layers in the order of the layer tree (the user set another order of drawing in QGIS, Layer "
                       "Order panel: the tree does not say what covers what):")
MAX_ORDER_NAMES = 15  # layers named when the order changed
MAX_STYLE_CHARS = 70  # of the style of one layer: its renderer, a colour, its labels
LINKS_HEADER = ("Links between the layers (parent.field ← child.field, what says it). The panels follow a relation or a "
                "database key, but none with a web service")
# Said after it when a form or a join is all that says one of them (adapters/modules/links.py ``told``)
LIKELY = ("; a form or a join only says a likely link, its values not checked here: the + button of the dock and the map "
          "of the relations offer it when they match, and the panels follow it once the user adds it")
MAX_LINKS = 12
# Token diet, lot 3: a request after the first sends what changed only, or this line.
UNCHANGED = "Project unchanged since the last request."
NOW_HEADER = "As they are now:"
# Two extents closer than this share of their size are the same view.
_SAME_VIEW = 1e-6


def _cut(text: str, size: int) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= size else text[:size] + "…"


def _extent(value: Any) -> Optional[List[float]]:
    """``[xmin, ymin, xmax, ymax]`` when ``value`` is four finite numbers."""
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    try:
        numbers = [float(item) for item in value]
    except (TypeError, ValueError):
        return None
    return numbers if all(math.isfinite(item) for item in numbers) else None


def _coordinates(extent: Sequence[float]) -> str:
    """Whole numbers for a projected extent, five decimals for one a few degrees wide."""
    span = max(extent[2] - extent[0], extent[3] - extent[1])
    digits = 0 if span >= 100 else 5
    return " ".join(f"{item:.{digits}f}" for item in extent)


def _crs(value: Any) -> str:
    """A CRS as the view gives it (an identifier, or the short description of one that has none), cut."""
    return _cut(str(value or ""), MAX_CRS_CHARS)


def _units(view: Mapping[str, Any]) -> str:
    """The units the project shows its measures in when they are not metres ("distances in feet, areas in acres")."""
    return _cut(str(view.get("project_units") or ""), MAX_CRS_CHARS)


def _map_line(view: Mapping[str, Any]) -> str:
    project_crs = _crs(view.get("project_crs"))
    parts: List[str] = [f"CRS {project_crs}"] if project_crs else []
    units = _units(view)
    if units:
        parts.append(f"measures shown to the user: {units}")
    if view.get("available"):
        scale = view.get("scale")
        if isinstance(scale, (int, float)) and math.isfinite(scale) and scale > 0:
            parts.append(f"scale 1:{round(scale)}")
        extent = _extent(view.get("extent"))
        if extent is not None:
            canvas_crs = _crs(view.get("canvas_crs")) or project_crs
            parts.append(f"visible extent{f' ({canvas_crs})' if canvas_crs != project_crs else ''} "
                         f"xmin ymin xmax ymax = {_coordinates(extent)}")
        active = view.get("active_layer_name")
        if active:
            parts.append(f"active layer: {_cut(active, 100)}")
    return "Map: " + ", ".join(parts) if parts else ""


def _drawn_line(view: Mapping[str, Any]) -> str:
    drawn = [item for item in (view.get("drawn_objects") or ()) if isinstance(item, Mapping) and item.get("count")]
    if not drawn:
        return ""
    return "Objects drawn in the dock: " + ", ".join(
        f"{_cut(item.get('name', ''), 100)} ({item.get('count', 0)})" for item in drawn[:MAX_SELECTIONS])


def _link_lines(state: Mapping[str, Any]) -> List[str]:
    """The links between the layers of a ``project_state``, under their header; [] without any. Which side of a join
    holds the key is said of none: the layer joined may have several rows for one feature (``links.stated``)."""
    links, names = state["links"], {key: _cut(row["name"], 60) for key, row in state["layers"].items()}
    lines = ["- {}.{} {} {}.{} ({})".format(
        names.get(parent, parent), _cut(field, 60), "=" if origin == "join" else "←", names.get(child, child),
        _cut(key, 60), "join, parent unknown" if origin == "join" else origin)
        for parent, field, child, key, origin in links]
    if state["more_links"]:  # not how many: one more would send the same lines again
        lines.append("- and more links")
    likely = any(origin in ("form", "join") for *_ends, origin in links)
    return [LINKS_HEADER + (LIKELY if likely else "") + ":", *lines] if lines else []


def _layer_line(row: Mapping[str, Any], project_crs: str) -> str:
    parts = [str(row.get("layer_kind") or "layer")]
    count = row.get("feature_count")
    if isinstance(count, int) and count >= 0:  # « ≈ » before what PostgreSQL only estimates (feature_count.Estimate)
        about = getattr(count, "estimated", False) is True
        parts.append(f"{'≈ ' if about else ''}{count} features")
    crs = str(row.get("crs_authid") or "")
    if crs and project_crs and crs != project_crs:
        parts.append(crs)
    group = row.get("group")
    if group:
        parts.append(f"group: {_cut(group, 60)}")
    if row.get("visible") is False:
        parts.append("hidden")
    expression = row.get("active_filter_expression") or ""
    if expression:
        parts.append(f"filter: {_cut(expression, MAX_FILTER_CHARS)}")
    style = row.get("style") or ""
    if style:
        parts.append(f"style: {_cut(style, MAX_STYLE_CHARS)}")
    return f"- {_cut(row.get('name', ''), 100)} ({', '.join(parts)})"


def project_state(layers: Iterable[Mapping[str, Any]], selections: Iterable[Mapping[str, Any]] = (),
                  view: Optional[Mapping[str, Any]] = None,
                  previous: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """What two requests are compared on: the layers with their filter and visibility, the selections, the view.

    ``previous``: the state before. A reading of the fields of the active layer that failed once (no field at all)
    keeps the fields of ``previous`` when the active layer is the same: the model was told them already. So do the
    links between the layers when they were not read (None), but for those of a layer that went. ``links`` are the
    ``MAX_LINKS`` first ones, those the model is told, and ``more_links`` whether there are others."""
    view = view or {}
    layers = list(layers)
    rows: Dict[str, Dict[str, Any]] = {}
    for row in layers:
        name = str(row.get("name", ""))
        rows[str(row.get("layer_id") or name)] = {
            "name": name, "filter": str(row.get("active_filter_expression") or ""),
            "visible": row.get("visible") is not False, "style": str(row.get("style") or "")}
    selected = {str(item.get("layer_id") or item.get("name", "")): (str(item.get("name", "")),
                                                                     int(item.get("selected_count") or 0))
                for item in selections if isinstance(item, Mapping)}
    project_crs = _crs(view.get("project_crs"))
    state = {"layers": rows, "selections": selected, "active": str(view.get("active_layer_name") or ""),
             "active_id": str(view.get("active_layer_id") or ""), "active_fields": _fields_text(view),
             "active_field_names": frozenset(str(name) for name in (view.get("active_fields") or ()) if str(name))}
    if previous and not state["active_field_names"] and _same_layer(previous, state):
        state["active_fields"] = previous.get("active_fields", "")
        state["active_field_names"] = previous.get("active_field_names", frozenset())
    links = view.get("links", ())
    if links is None:
        state["links"] = tuple(link for link in (previous or {}).get("links", ()) if link[0] in rows and link[2] in rows)
        state["more_links"] = (previous or {}).get("more_links", False)
    else:  # by the ids of the layers: a new name is a change of the layer, not of its links
        state["links"] = tuple((link["parent"], link["parent_field"], link["child"], link["child_field"],
                                link["origin"]) for link in links[:MAX_LINKS])
        state["more_links"] = len(links) > MAX_LINKS
    return {**state,
            "lines": {str(row.get("layer_id") or row.get("name", "")): _layer_line(row, project_crs) for row in layers},
            "drawn": _drawn_line(view),
            "crs": project_crs, "canvas_crs": _crs(view.get("canvas_crs")) or project_crs, "units": _units(view),
            "extent": _extent(view.get("extent")) if view.get("available") else None}


def _fields_text(view: Mapping[str, Any]) -> str:
    """The names of the fields of the active layer (``active_fields`` of the view), "" without any.

    The quality gate of the token diet (qwen3:8b, 2026-11-17): with the state of the project and no field in it, a
    small model wrote "dep", "department" or "code_dep" for the field "dept" in 11 runs of 12 instead of reading the
    fields first; with this line, it used the right field in 3 runs of 3. The values are never sent here."""
    names = [str(name) for name in (view.get("active_fields") or ()) if str(name)]
    if not names:
        return ""
    shown = ", ".join(_cut(name, 60) for name in names[:MAX_FIELDS])
    return shown if len(names) <= MAX_FIELDS else f"{shown} and {len(names) - MAX_FIELDS} more"


def _names(names: Sequence[str]) -> str:
    shown = ", ".join(_cut(name, 100) for name in names[:MAX_NAMES])
    return shown if len(names) <= MAX_NAMES else f"{shown} and {len(names) - MAX_NAMES} more"


def _moved(before: Optional[Sequence[float]], after: Optional[Sequence[float]]) -> bool:
    if before is None or after is None:
        return False
    size = max(abs(after[2] - after[0]), abs(after[3] - after[1]), abs(before[2] - before[0]),
               abs(before[3] - before[1]))
    return any(abs(a - b) > size * _SAME_VIEW for a, b in zip(before, after))


MAX_OLD_NAME = 60  # of a renamed layer: it only says which layer it was


def _renamed(kept: Sequence[Any]) -> List[str]:
    """``old -> new`` for each layer of ``kept`` (pairs of rows) whose name changed."""
    return [f"{_cut(was['name'], MAX_OLD_NAME)} -> {_cut(row['name'], 100)}" for was, row in kept
            if was["name"] != row["name"]]


def too_many_renames(before: Mapping[str, Any], after: Mapping[str, Any]) -> bool:
    """More renamed layers than the line of changes names: the model could not learn their new names from it."""
    old, new = before.get("layers", {}), after.get("layers", {})
    return len(_renamed([(old[key], row) for key, row in new.items() if key in old])) > MAX_NAMES


def _same_layer(before: Mapping[str, Any], after: Mapping[str, Any]) -> bool:
    """The active layer of two states is one layer: by id, by name for a state that has none."""
    if before.get("active_id") and after.get("active_id"):
        return before["active_id"] == after["active_id"]
    return before.get("active", "") == after.get("active", "")


def _view_changes(before: Mapping[str, Any], after: Mapping[str, Any]) -> List[str]:
    """The lines about the map and the active layer: CRS, active layer and its fields, where the view looks now.

    The model keeps the state of its first request in its history: what moved is said with its new value, a
    coordinate or a CRS it would otherwise go on assuming."""
    lines: List[str] = []
    crs, canvas = after.get("crs", ""), after.get("canvas_crs", "")
    project_moved = bool(crs and before.get("crs") and crs != before["crs"])
    if project_moved:
        lines.append(f"- project CRS is now: {crs}")
    units = after.get("units", "")
    if units != before.get("units", units):  # a state kept without them says nothing of a change
        lines.append(f"- measures shown to the user are now: {units or 'in metres and square metres'}")
    was_canvas = before.get("canvas_crs", "")
    if canvas and was_canvas and canvas != was_canvas and not (project_moved and canvas == crs):
        lines.append(f"- map canvas CRS is now: {canvas}")
    fields = after.get("active_fields") or ""
    if not after.get("active"):
        if before.get("active"):
            lines.append("- no active layer now")
    elif not _same_layer(before, after):
        lines.append(f"- active layer is now: {_cut(after['active'], 100)}" + (f" (fields: {fields})" if fields else ""))
    elif after.get("active_field_names") and after["active_field_names"] != before.get("active_field_names"):
        # The names as a set (their order is not a change), and none read is a reading that failed, not no field.
        lines.append(f"- fields of the active layer are now: {fields}")
    extent = after.get("extent")
    if _moved(before.get("extent"), extent):
        where = f" ({canvas})" if canvas and canvas != crs else ""
        lines.append(f"- the map view moved: visible extent{where} xmin ymin xmax ymax = {_coordinates(extent)}")
    return lines


def project_changes(before: Mapping[str, Any], after: Mapping[str, Any]) -> List[str]:
    """One line per kind of change between two ``project_state``: what the user did between two requests."""
    old, new = before.get("layers", {}), after.get("layers", {})
    lines: List[str] = []

    def say(label: str, names: List[str]) -> None:
        if names:
            lines.append(f"- {label}: {_names(names)}")

    say("layers added", [row["name"] for key, row in new.items() if key not in old])
    say("layers removed", [row["name"] for key, row in old.items() if key not in new])
    kept = [(old[key], row) for key, row in new.items() if key in old]
    # By id, so a renamed layer is not a removed one and a new one: the model calls it by its new name, which is
    # all the line is worth: each side is cut alone, the new one at the length of a layer line.
    renamed = _renamed(kept)
    if renamed:
        more = f" and {len(renamed) - MAX_NAMES} more" if len(renamed) > MAX_NAMES else ""
        lines.append("- layers renamed: " + ", ".join(renamed[:MAX_NAMES]) + more)
    say("filter changed", [row["name"] for was, row in kept if row["filter"] and row["filter"] != was["filter"]])
    say("filter removed", [row["name"] for was, row in kept if was["filter"] and not row["filter"]])
    say("now shown", [row["name"] for was, row in kept if row["visible"] and not was["visible"]])
    say("now hidden", [row["name"] for was, row in kept if was["visible"] and not row["visible"]])
    say("style changed", [row["name"] for was, row in kept if row.get("style") and was.get("style") != row["style"]])
    kept_old, kept_new = [key for key in old if key in new], [key for key in new if key in old]
    if kept_old != kept_new:  # the layers that stayed, in another order: the order the tree has now, top first
        names = [_cut(new[key]["name"], 40) for key in kept_new]
        # All of them (the ones that did not move say where the others went), up to the layers a summary lists.
        shown = ", ".join(names[:MAX_ORDER_NAMES]) + (" ..." if len(names) > MAX_ORDER_NAMES else "")
        lines.append(f"- layer order changed, top first: {shown}")
    was_selected, selected = before.get("selections", {}), after.get("selections", {})
    say("selection changed", [f"{name} ({count} selected)" for key, (name, count) in selected.items()
                              if key in new and was_selected.get(key, ("", 0))[1] != count])
    say("selection cleared", [name for key, (name, _) in was_selected.items() if key in new and key not in selected])
    # The CRS, the active layer and the view first before the cap: what the model most needs not to be wrong on.
    view = _view_changes(before, after)
    room = MAX_CHANGES - len(view)
    if len(lines) > room:
        lines = lines[:room - 1] + [f"- and {len(lines) - room + 1} more changes (read the layers to see them)"]
    return lines + view


def project_summary(layers: Iterable[Mapping[str, Any]], selections: Iterable[Mapping[str, Any]] = (),
                    view: Optional[Mapping[str, Any]] = None, before: Optional[Mapping[str, Any]] = None) -> str:
    """A short text: the map, each layer with its kind, count and filter, the selections. Empty without layers.

    Args:
        layers: Rows of ``list_layers``, in the order of the layer tree.
        selections: ``selections`` of ``map_context``.
        view: The rest of ``map_context`` (CRS, extent, scale, active layer); nothing is said of the map without it.
            Its ``drawn_objects`` adds a line when objects drawn in the dock select on a raster, its ``links`` one for
            each link between the layers (the ids of the two, their fields, what says it).
        before: ``project_state`` when the previous answer ended; what differs now is listed as changed since.
    """
    rows = list(layers)
    view = view or {}
    if not rows:  # an empty project says nothing, but the units the instructions send the model to
        units = _units(view)
        return f"{HEADER}\nMap: measures shown to the user: {units}" if units else ""
    chosen = [item for item in selections if isinstance(item, Mapping)]
    lines: List[str] = [HEADER]
    map_line = _map_line(view)
    if map_line:
        lines.append(map_line)
    fields = _fields_text(view)
    if fields:
        lines.append(f"Fields of the active layer: {fields}")
    project_crs = _crs(view.get("project_crs"))
    if len(rows) > 1:
        lines.append(CUSTOM_ORDER_HEADER if view.get("custom_order") else LAYERS_HEADER)
    lines.extend(_layer_line(row, project_crs) for row in rows[:MAX_LAYERS])
    if len(rows) > MAX_LAYERS:
        lines.append(f"- and {len(rows) - MAX_LAYERS} more layers")
    state = project_state(rows, chosen, view, before)
    lines.extend(_link_lines(state))
    if chosen:
        lines.append("Selected: " + ", ".join(f"{_cut(item.get('name', ''), 100)} ({item.get('selected_count', 0)})"
                                              for item in chosen[:MAX_SELECTIONS]))
    else:
        lines.append("Selected: nothing")
    drawn = _drawn_line(view)
    if drawn:
        lines.append(drawn)
    if before is not None:
        changes = project_changes(before, state)
        if changes:
            lines.extend([CHANGES_HEADER] + changes)
    return "\n".join(lines)


def project_update(layers: Iterable[Mapping[str, Any]], selections: Iterable[Mapping[str, Any]] = (),
                   view: Optional[Mapping[str, Any]] = None, before: Optional[Mapping[str, Any]] = None) -> str:
    """What changed in the project since ``before`` (``project_state`` when the last answer ended), or ``UNCHANGED``:
    the request after the first, whose history holds the whole state already (token diet, lot 3)."""
    rows = list(layers)
    chosen = [item for item in selections if isinstance(item, Mapping)]
    state = project_state(rows, chosen, view, before)
    if before and too_many_renames(before, state):
        # The line cannot name them all: the whole state goes again, as after a rewrite of the history.
        return project_summary(rows, chosen, view)
    changes = project_changes(before or {}, state)
    current: List[str] = []
    if before and "lines" in before:
        current = [line for key, line in state["lines"].items() if before["lines"].get(key) != line]
        if len(current) > MAX_LAYERS:
            current = current[:MAX_LAYERS] + [f"- and {len(current) - MAX_LAYERS} more changed layers (read the layers)"]
        if state["drawn"] != before.get("drawn", ""):
            current.append(state["drawn"] or "Objects drawn in the dock: none")
        if set(state["links"]) != set(before.get("links", ())) or (
                state["more_links"] != before.get("more_links", False)):
            current.extend(_link_lines(state) or ["Links between the layers: none"])
    if not changes and not current:
        return UNCHANGED
    return "\n".join([CHANGES_HEADER] + changes + ([NOW_HEADER] + current if current else []))
