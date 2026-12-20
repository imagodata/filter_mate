# -*- coding: utf-8 -*-
"""What FILTERING keeps when the panel above it is replaced by another one, on another layer.

Decided on 20/12/2026 (« Tout garder »): « il faut que ce soit facile et penser de changer juste le panneau du haut
en conservant une sorte de filtering en bas ». FILTERING keeps its options layer by layer: under another panel, on
another layer, the layers to filter, the relation and the distance were to be set again, and since the offers of « + »
tick no layer for the user (« Celles que je coche »), ticked again at each change of the panel above.

The layer it goes to takes, of the layer it leaves, each of the three it has none of its own for: its layers to filter
(but itself, and those the project no longer has), its relation, its distance. What it has of its own stays: one
option at a time, so that a distance « + » measured for the layer is not replaced by that of another one.

What a layer took this way is not its own: it follows FILTERING again the next time, until the user sets it for that
layer (``carried``). Taken once and then held as its own, the layer showed an old copy of FILTERING at each return
(review of 20/12/2026). It follows it when FILTERING no longer uses the option too: a distance turned off under one
panel is turned off for the layer that took it; and an option the user turned off for that layer stays off, it was
ticked again at each change (third review of 20/12/2026).

Known limits: what a layer took is remembered for the session, so that after the project is opened again it is the
layer's own; a raster or a point cloud FILTERING lists by an option is not carried to another layer.
"""
from typing import Any, Callable, Dict, Mapping, Optional

# Each option FILTERING keeps, and the box that says it is used (``core/agent/panel_options._FILTERING_BOXES``)
KEPT = (("layers_to_filter", "has_layers_to_filter"), ("geometric_predicates", "has_geometric_predicates"),
        ("buffer_value", "has_buffer_value"))
BOXES = {box: key for key, box in KEPT}


def _value(key: str, value: Any, present: Callable[[str], bool], but: str = "") -> Any:
    """A value as it is used: an empty list, no distance, layers to filter that are all gone are none (None)."""
    if not value:
        return None
    if key == "layers_to_filter":
        value = [target for target in value if isinstance(target, str) and target != but and present(target)]
    elif key == "geometric_predicates":
        value = list(value)
    return value or None


def _used(options: Mapping[str, Any], key: str, box: str, present: Callable[[str], bool], but: str = "") -> Any:
    """The value of an option that is used: None for a box unchecked, or no value (``_value``)."""
    return _value(key, options.get(key), present, but) if options.get(box) else None


def _same(key: str, one: Any, other: Any) -> bool:
    if one is None or other is None:
        return one is other
    if key == "buffer_value":
        try:
            return float(one) == float(other)
        except (TypeError, ValueError):
            return False
    try:
        return sorted(one) == sorted(other)  # the lists of the dock are in the order of its fields
    except TypeError:
        return False


def kept(before: Mapping[str, Any], now: Mapping[str, Any], layer_id: str, present: Callable[[str], bool],
         carried: Optional[Mapping[str, Any]] = None, there: Optional[Callable[[str], bool]] = None) -> Dict[str, Any]:
    """The options the layer ``layer_id`` takes of the one FILTERING leaves, as ``set_layer_options`` takes them.

    Args:
        before: The options « filtering » of the layer FILTERING leaves, as FILTERING shows them.
        now: Those of the layer it goes to.
        layer_id: That layer: never one of its own layers to filter.
        present: Whether a layer to filter is one FILTERING gives to another layer: one the project has, and one a
            vector layer filters.
        carried: What that layer took of FILTERING the times before, ``{option: value}``: an option it still has
            that way is not its own.
        there: Whether a layer to filter that layer has is one of the project, whatever it is (a raster it lists by
            an option is its own); ``present`` by default.

    Returns:
        ``{option: value}`` for what it takes, and ``{box: False}`` for an option it took before that FILTERING no
        longer uses. Empty when the layer has its own for each, or the other one has nothing to give. A list that
        holds nothing ``present`` gives to that layer (itself alone, rasters) is no list to give: one it took before
        is given back then, as for a box unticked.
    """
    changes: Dict[str, Any] = {}
    carried, there = carried or {}, there or present
    for key, box in KEPT:
        value = _used(before, key, box, present, layer_id)
        mine = _used(now, key, box, there, layer_id)
        # What it took, as it reads now: a layer to filter gone since is no longer of the list it took
        took = _value(key, carried.get(key), there, layer_id) if key in carried else None
        borrowed = mine is not None and took is not None and _same(key, mine, took)
        if value is None:
            if borrowed:
                changes[box] = False  # turned off, or emptied, under the panel of before: given back
            continue
        if mine is None:
            if key in carried and not now.get(box):
                # It took it, and has it turned off since: off for that layer, by the user, whatever became of the
                # layers it had taken (fourth review of 20/12/2026: all gone, the box was ticked again)
                continue
        elif _same(key, mine, value) or not borrowed:
            continue  # what FILTERING shows already, or its own: set for that layer, by the user or by « + »
        changes[key] = value
    return changes
