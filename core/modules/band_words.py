"""What the band over the splitter says of the layers of a duo, in one sentence; independent of QGIS and Qt.

Chosen by the user on 18/12/2026: the band counts « N of M », with a verb for each state, « 24 of 48 places chosen »
while the choices wait for Filter, « 57 of 300 places kept » once the layers are filtered. Its link follows: it clears
the choices, then removes the filter (ui/widgets/criteria_band.py).
"""
from __future__ import annotations

from typing import Callable, NamedTuple, Tuple

CHOSEN, KEPT = "chosen", "kept"


class Counted(NamedTuple):
    """A layer the band counts.

    Attributes:
        count: What it selects or shows, as the user reads it: « 1 200 », or the area a raster keeps, « 12.0 % ».
        total: What it has without the choice or without its filter; "" when it is not known.
    """

    layer_id: str
    name: str
    count: str
    total: str = ""


class Said(NamedTuple):
    """What the band says: ``CHOSEN`` while the choices wait for Filter, ``KEPT`` once the layers are filtered.

    Attributes:
        filtered: A layer of the panels holds a filter, that the link of the band removes: one it counts or not (a
            point cloud, a web service), whatever the state (a choice made after a filter waits over it).
        waiting: A choice waits for Filter, whether it selects something countable or not (a raster, a point cloud,
            a choice that selects nothing); never in a panel that applies by itself.
    """

    state: str = ""
    layers: Tuple[Counted, ...] = ()
    filtered: bool = False
    waiting: bool = False


def told(state: str, layers, filtered: bool = False, waiting: bool = False) -> Said:
    """``Said``, with no state when no layer tells."""
    layers = tuple(layers)
    return Said(state if layers else "", layers, bool(filtered), bool(waiting))


REST = "rest"


def aspect(said: Said) -> str:
    """How the band looks (chosen by the user on 18/12/2026, three aspects): ``CHOSEN`` in the selection colour of the
    project while a choice waits for Filter, over a filter too, whatever it selects; ``KEPT`` in blue once a layer of
    the panels is filtered; ``REST`` in grey otherwise."""
    if said.state == CHOSEN or said.waiting:
        return CHOSEN
    return KEPT if said.filtered else REST


# In the order of an English sentence; a translation puts the words in its own. The verb is said once, on the first
# layer: « 57 of 300 places kept · 46 of 800 trees ».
WORDS = {
    (CHOSEN, True): "{count} of {total} {layer} chosen",
    (CHOSEN, False): "{count} {layer} chosen",
    (KEPT, True): "{count} of {total} {layer} kept",
    (KEPT, False): "{count} {layer} kept",
    ("", True): "{count} of {total} {layer}",
    ("", False): "{count} {layer}",
}


def sentence(said: Said, translate: Callable[[str], str] = str) -> str:
    """The sentence of ``said``, "" when it says nothing."""
    parts = []
    for index, layer in enumerate(said.layers):
        words = WORDS[(said.state if index == 0 else "", bool(layer.total))]
        told_by = dict(count=layer.count, total=layer.total, layer=layer.name)
        try:
            parts.append(translate(words).format(**told_by))
        except (KeyError, IndexError, ValueError):  # a translation with a brace lost: said in English, not an error
            parts.append(words.format(**told_by))
    return " · ".join(parts)
