# -*- coding: utf-8 -*-
"""The panels that go with the layers they read, into the project a GeoPackage export writes beside the data
(core/export/gpkg_layer_tree_writer.py). Independent of QGIS and Qt.

What goes: the panels, their widgets, their duos, where they stand, the pages of the panels window, « Filter directly »,
and the links the widgets count by. What stays: a widget whose layer is not exported, and with it a panel left empty;
what was chosen and what was filtered, for the file holds the features that were left; and the values of the features
that are not in the file, which a list or a range keeps (``wanted``, ``with_domains``).

Layers have other ids there: each reference to one is asked of ``stands_for``, which gives the id and the name the
layer has where the panels go, None for one that does not go.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Collection, Dict, FrozenSet, List, Mapping, NamedTuple, Optional, Sequence, Tuple

from . import kinds, model, page_state, panel_layout, twins
from .choosers import OTHER_VIEW, RELATED, TITLE
from .facets import Link

Reference = Mapping[str, Any]  # ``layer_id``, ``layer_name``
Place = Tuple[str, str]  # the id and the name of a layer where the panels go
Field = Tuple[str, str, str]  # the id of a layer, the name of a field, "values" or "range": two panels may have both
StandsFor = Callable[[Reference], Optional[Place]]
_TIME = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d+)?(Z|[+-]\d\d:?\d\d)?$")


class Carried(NamedTuple):
    """The panels of a project read for an export, their layers under the ids of that project."""

    modules: List[Dict[str, Any]]
    known: FrozenSet[str] = frozenset()  # the panels and the widgets the project had: what stays is forgotten by these
    layout: Optional[Dict[str, Any]] = None  # None: the project has none of its own, its panels are those of a profile
    pages: Mapping[str, Dict[str, Any]] = {}
    apart: FrozenSet[str] = frozenset()
    direct: bool = False
    links: Tuple[Link, ...] = ()


def names_of(modules: Sequence[Mapping[str, Any]]) -> FrozenSet[str]:
    """The ids of the panels and of their widgets."""
    return frozenset(module["id"] for module in modules) | frozenset(
        row["id"] for module in modules for row in module["rows"])


def layers_of(modules: Sequence[Mapping[str, Any]]) -> FrozenSet[str]:
    """The ids of the layers the widgets read, their linked ones and the targets of the spatial filters included."""
    found = set()
    for row in (row for module in modules for row in module["rows"]):
        others = [row, row.get("per"), row.get("related"), (row.get(OTHER_VIEW) or {}).get("related"),
                  *(row.get("targets") or ())]
        found.update(other.get("layer_id") for other in others if isinstance(other, dict))
    return frozenset(layer for layer in found if layer)


def _moved(reference: Reference, stands_for: StandsFor) -> Optional[Dict[str, Any]]:
    place = stands_for(reference)
    return None if place is None else dict(reference, layer_id=place[0], layer_name=place[1])


def _with_related(row: Dict[str, Any], stands_for: StandsFor) -> Dict[str, Any]:
    """``row`` and the layer linked to its feature; without it when that one does not go."""
    if not isinstance(row.get("related"), dict):
        return row
    related = _moved(row["related"], stands_for)
    rest = {name: value for name, value in row.items() if name != "related"}
    if related is not None:
        return dict(rest, related=related)
    # Sorted by what is linked, the most first: by their names now, from the first one
    return dict(rest, sort=TITLE, descending=False) if rest.get("sort") == RELATED else rest


def _row(row: Dict[str, Any], stands_for: StandsFor) -> Optional[Dict[str, Any]]:
    """``row`` where the panels go; None for one that stays: its layer does, or the one it counts by, or its kind is
    not known here and what it reads neither. A choice made on the map is a choice, with no widget of its own."""
    if kinds.get(row.get("kind")) is None or kinds.hidden(row["kind"]):
        return None
    moved = _moved(row, stands_for)
    if moved is None:
        return None
    if isinstance(moved.get("per"), dict):
        moved["per"] = _moved(moved["per"], stands_for)
        if moved["per"] is None:
            return None
    moved = _with_related(moved, stands_for)
    if isinstance(moved.get(OTHER_VIEW), dict):
        moved[OTHER_VIEW] = _with_related(moved[OTHER_VIEW], stands_for)
    if isinstance(moved.get("targets"), list):
        targets = [_moved(target, stands_for) for target in moved["targets"]]
        moved["targets"] = [target for target in targets
                            if target is not None and target["layer_id"] != moved["layer_id"]]
    if "by_layer" in moved:
        moved["by_layer"] = {}  # what was chosen in the other layers this filter started from
    if moved["kind"] == "spatial":
        moved["chosen"] = []  # what was chosen before an expression was written instead: ``model.neutral`` leaves it
    return moved


def carried(modules: Sequence[Dict[str, Any]], stands_for: StandsFor) -> List[Dict[str, Any]]:
    """``modules`` where they go, unchanged here: nothing chosen, nothing filtered, without what stays."""
    out = []
    for module in modules:
        rows = [row for row in (_row(row, stands_for) for row in model.neutral(module)["rows"]) if row is not None]
        if rows:
            out.append({**{name: value for name, value in module.items()
                           if name not in ("applied_settings", "dashboard")}, "rows": rows, "applied": {}})
    return model.settled(out)


# --- the values of a list, the ends of a range: those of the file ----------------------------------------------------


def wanted(modules: Sequence[Mapping[str, Any]]) -> Dict[Field, FrozenSet[Any]]:
    """The lists and the ranges whose values are read again in the file, with the values to look for there
    (``as_written``); none for a range."""
    found: Dict[Field, FrozenSet[Any]] = {}
    for row in (row for module in modules for row in module["rows"]):
        if row["kind"] in ("range", "values") and row.get("field"):
            key = (row["layer_id"], row["field"], row["kind"])
            found[key] = found.get(key, frozenset()) | frozenset(map(as_written, row.get("values") or ()))
    return found


def as_written(value: Any) -> Any:
    """A value as a panel and a GeoPackage both write it: a time ends there with its thousandths and a Z; yes is 1 as
    it is."""
    time = _TIME.match(value) if isinstance(value, str) else None
    if time is None:
        return value
    zone = (time[2] or "Z").replace(":", "")
    return time[1] + ("" if zone in ("Z", "+0000", "-0000") else zone)


def with_domains(modules: Sequence[Dict[str, Any]], found: Mapping[Field, Any]) -> List[Dict[str, Any]]:
    """``modules`` whose lists and ranges say what the file holds, and nothing of the features left out of it.

    Args:
        found: For a list, its values that are in the file (``as_written``); for a range, ``(lowest, highest)``. A
            field that was not read is not there: its widget does not go, for what it would say of the others.
    """
    out = []
    for module in modules:
        rows = [row for row in (_with_domain(row, found) for row in module["rows"]) if row is not None]
        if rows:
            out.append(dict(module, rows=rows))
    return model.settled(out)


def _with_domain(row: Dict[str, Any], found: Mapping[Field, Any]) -> Optional[Dict[str, Any]]:
    if row["kind"] not in ("range", "values") or not row.get("field"):
        return row
    held = found.get((row["layer_id"], row["field"], row["kind"]))
    if row["kind"] == "range":
        low, high = held or (None, None)
        if low is None or high is None:
            return None
        return dict(row, minimum=low, maximum=high, low=low, high=high)
    values = [value for value in row["values"] if as_written(value) in (held or ())]
    return dict(row, values=values, chosen=list(values)) if values else None


# --- the entries of the project ----------------------------------------------------------------------------------------


def _layout_left(layout: Mapping[str, Any], gone: Collection[str]) -> Dict[str, Any]:
    """``layout`` without the panels and the widgets ``gone``; a name no panel of the project had keeps its place."""
    keys = {model.section_key(name) for name in gone if "." not in name}
    left = panel_layout.clean(layout)

    def kept(names: Sequence[str]) -> List[str]:
        return [name for name in names if name not in keys and name not in gone]

    left["rails"] = {zone: kept(names) for zone, names in left["rails"].items()}
    left["panels"] = [names for names in map(kept, left["panels"]) if names]
    left["rows"] = {host: kept(names) for host, names in left["rows"].items() if host not in keys}
    window = left.get("window")
    if window:
        members = window["members"]
        page = page_state.forgotten({"": {"page": members, "grid": window.get("grid", {}),
                                          "zones": window.get("zones", {})}},
                                    sorted(keys), sorted(name for name in gone if "." in name))[""]
        widths = dict(zip(members, window["sizes"])) if window["sizes"] else {}
        window.update(members=page["page"], grid=page["grid"], zones=page["zones"],
                      sizes=[widths[name] for name in page["page"]] if widths else [])
    return panel_layout.clean(left)


def entries(panels: Carried) -> Dict[str, Any]:
    """``{key: text, or yes or no}``: what a project keeps of ``panels`` under « FilterMate »
    (adapters/modules/store.py, layout_store.py, pages_store.py, twins_store.py); nothing without a panel."""
    if not panels.modules:
        return {}
    gone = panels.known - names_of(panels.modules)
    out: Dict[str, Any] = {"modules": model.dumps(panels.modules), "filter_directly": bool(panels.direct)}
    if panels.layout is not None:
        out["ui_layout"] = panel_layout.dumps(_layout_left(panels.layout, gone))
    if panels.pages:
        left = page_state.forgotten(panels.pages, sorted(model.section_key(name) for name in gone if "." not in name),
                                    sorted(name for name in gone if "." in name))
        # A page that loses all its panels does not go: its name may say what they were
        left = {name: page for name, page in left.items() if page["page"] or not panels.pages[name]["page"]}
        if left:
            out["panel_pages"] = page_state.dump_pages(left)
    apart = twins.still_apart(panels.modules, panels.apart)
    if apart:
        out["panel_twins_apart"] = twins.dump_apart(apart)
    return out


def _renamed(row: Dict[str, Any], places: Mapping[str, Place]) -> Dict[str, Any]:
    """``row`` whose expressions name the layers by their id where it goes: « aggregate('parcels_1a2b', …) »."""
    ids = "|".join(re.escape(name) for name in sorted(places, key=len, reverse=True))

    def said(name: str, value: Any) -> Any:
        if name == OTHER_VIEW and isinstance(value, dict):
            return {inner: said(inner, held) for inner, held in value.items()}
        if ids and isinstance(value, str) and (name.endswith("expression") or name == "subtitle"):
            return re.sub(rf"(?<!\w)(?:{ids})(?!\w)", lambda found: places[found.group()][0], value)
        return value
    return {name: said(name, value) for name, value in row.items()}


def moved(panels: Carried, places: Mapping[str, Place]) -> Carried:
    """``panels`` among the layers ``places``: ``{id here: (id, name) there}``."""
    def stands_for(reference: Reference) -> Optional[Place]:
        return places.get(str(reference.get("layer_id") or ""))

    modules = [dict(module, rows=[_renamed(row, places) for row in module["rows"]])
               for module in carried(panels.modules, stands_for)]
    return panels._replace(modules=modules, links=tuple(
        link._replace(parent=places[link.parent][0], child=places[link.child][0])
        for link in panels.links if link.parent in places and link.child in places))
