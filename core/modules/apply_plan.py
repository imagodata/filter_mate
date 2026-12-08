"""Compile an enabled tab to spatial steps and field conditions, without QGIS."""
from dataclasses import dataclass
import json

from . import kinds
from .cross import fingerprint


@dataclass(frozen=True)
class Plan:
    cross: tuple
    conditions: dict
    layers: tuple
    spatial: tuple = ()  # the rows of the spatial filter that choose something; Task 4 compiles them


def plan(module, quote_field, quote_value):
    cross, spatial, conditions, layers = [], [], {}, []
    for row in module["rows"]:
        kind = kinds.get(row.get("kind"))
        if kind is None or not row.get("on", True):
            continue
        if kind.role == kinds.CROSS and row.get("chosen"):
            cross.append(row)
            layers.extend(target["layer_id"] for target in row["targets"])
            if row.get("filter_source", True):
                # The source keeps the features chosen in the list, as FILTERING keeps the ones picked.
                keys = ", ".join(quote_value(key) for key in row["chosen"])
                conditions.setdefault(row["layer_id"], []).append(f"{quote_field(row['key'])} IN ({keys})")
                layers.append(row["layer_id"])
        elif kind.role == kinds.SPATIAL and (row.get("chosen") or row.get("expression") or row.get("by_layer")):
            spatial.append(row)
            layers.extend(target["layer_id"] for target in row["targets"])
            if row.get("filter_source", True):
                layers.append(row["layer_id"])
        elif kind.role == kinds.FIELD and kind.condition is not None:
            condition = kind.condition(row, quote_field, quote_value)
            if condition:
                conditions.setdefault(row["layer_id"], []).append(condition)
                layers.append(row["layer_id"])
    layers.extend(module.get("applied", {}))
    return Plan(tuple(cross), {key: tuple(value) for key, value in conditions.items()},
                tuple(dict.fromkeys(layers)), tuple(spatial))


def status(module, subsets):
    applied = module.get("applied", {})
    if not applied:
        return "none"
    return "applied" if all(layer_id in subsets and fingerprint(subsets[layer_id]) == state["print"]
                            for layer_id, state in applied.items()) else "changed"


_DISPLAY_ONLY = ("id", "title", "icon", "layer_name", "display", "on", "collapsed", "show_title")


def _criteria(rows):
    """The rows without their display metadata, their targets reduced to what filters."""
    result = [{key: value for key, value in row.items() if key not in _DISPLAY_ONLY} for row in rows]
    for row in result:
        row["targets"] = [{"layer_id": target["layer_id"], "centroid": target.get("centroid", False)}
                          for target in row["targets"]]
    return result


def settings(module):
    """Fingerprint effective criteria, excluding display metadata and indicator rows."""
    prepared = plan(module, json.dumps, json.dumps)
    conditions = {key: sorted(value) for key, value in prepared.conditions.items()}
    return fingerprint(json.dumps(dict(cross=_criteria(prepared.cross), conditions=conditions,
                                       **({"spatial": _criteria(prepared.spatial)} if prepared.spatial else {})),
                                  sort_keys=True))
