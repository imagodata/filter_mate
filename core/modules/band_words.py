"""What the band over the splitter says of the layers of a duo, in one sentence; independent of QGIS and Qt.

Chosen by the user on 18/12/2026: the band counts « N of M », with a verb for each state, « 24 of 48 places chosen »
while the choices wait for Filter, « 57 of 300 places kept » once the layers are filtered. Its link follows: it clears
the choices, then removes the filter (ui/widgets/criteria_band.py).
"""
from __future__ import annotations

import re
from typing import Callable, NamedTuple, Tuple

CHOSEN, KEPT = "chosen", "kept"


class Counted(NamedTuple):
    """A layer the band counts.

    Attributes:
        count: What it selects or shows, as the user reads it: « 1 200 », or the area a raster keeps, « 12.0 % ».
        total: What it has without the choice or without its filter; "" when it is not known.
        by: The panels that filtered it, when it is not one of those the band is about; none otherwise. In the band
            of a block of the panels window, the other blocks that filtered it, as the window names them. Each name by
            itself: « Shops, 2026 » is one panel, not two (25/12/2026).
        held: It holds a filter the band can remove: its line of the list of layers has a cross.
        also: The panels the band is about filtered it too, besides those of ``by`` (a block of the panels window):
            « kept, also by « Sites » ».
    """

    layer_id: str
    name: str
    count: str
    total: str = ""
    by: Tuple[str, ...] = ()
    held: bool = False
    also: bool = False


class Said(NamedTuple):
    """What the band says: ``CHOSEN`` while the choices wait for Filter, ``KEPT`` once the layers are filtered.

    Attributes:
        filtered: A layer of the panels holds a filter, that the link of the band removes: one it counts or not (a
            point cloud, a web service), whatever the state (a choice made after a filter waits over it).
        waiting: A choice waits for Filter, whether it selects something countable or not (a raster, a point cloud,
            a choice that selects nothing); never in a panel that applies by itself.
        theirs: The filter of its layers is that of other panels alone (a block of the panels window that filtered
            none of them itself): not the colour of a filter of its own (``aspect``).
    """

    state: str = ""
    layers: Tuple[Counted, ...] = ()
    filtered: bool = False
    waiting: bool = False
    theirs: bool = False


def told(state: str, layers, filtered: bool = False, waiting: bool = False, theirs: bool = False) -> Said:
    """``Said``, with no state when no layer tells."""
    layers = tuple(layers)
    return Said(state if layers else "", layers, bool(filtered), bool(waiting), bool(filtered) and bool(theirs))


REST = "rest"


def aspect(said: Said) -> str:
    """How the band looks (chosen by the user on 18/12/2026, three aspects): ``CHOSEN`` in the selection colour of the
    project while a choice waits for Filter, over a filter too, whatever it selects; ``KEPT`` in blue once a layer of
    the panels is filtered; ``REST`` in grey otherwise. In grey too, the band of a block of the panels window whose
    layers hold the filter of other blocks alone (``theirs``, 20/12/2026): blue says a filter of its own, that its
    « Unfilter » takes back; its words name the blocks that filtered them."""
    if said.state == CHOSEN or said.waiting:
        return CHOSEN
    return KEPT if said.filtered and not said.theirs else REST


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


BY = "{said} by « {panel} »"
ALSO = "{said}, also by « {panel} »"  # the block filtered it too (``Counted.also``)
PLACES = re.compile(r"\{(\w+)\}")


def _said(translate: Callable[[str], str], words: str, **told_by: str) -> str:
    """``words`` translated and filled; in English when the translation lost or mangled one of its fields."""
    translated = translate(words)
    if all("{" + name + "}" in translated for name in PLACES.findall(words)):
        try:
            return translated.format(**told_by)
        except (AttributeError, IndexError, KeyError, ValueError):  # a brace lost: said in English, not an error
            pass
    return words.format(**told_by)


def first(said: Said) -> Said:
    """``said`` of its first layer alone: what the band writes in full, the others behind « + N layers »."""
    return said._replace(layers=said.layers[:1])


def brief(said: Said, verb: bool = True) -> Said:
    """``said`` of its first layer, without what it has in all: « 29 shops chosen » that the band writes when « 29 of
    48 shops chosen » does not fit, rather than « 29 of 48 sh… » (20/12/2026); without ``verb``, « 29 shops », the
    sign and the colour of the band saying the state. The tooltip says the whole sentence."""
    return said._replace(layers=tuple(layer._replace(total="") for layer in said.layers[:1]),
                         state=said.state if verb else "")


def each(said: Said) -> Tuple[Said, ...]:
    """``said`` of each of its layers: the lines of the list of layers, each with the verb of the state. « kept » only
    on the first one, as in the sentence, and on those that hold a filter of the panels: the others say their count."""
    return tuple(said._replace(layers=(layer,), state=said.state if said.state != KEPT or index == 0 or layer.held
                               else "")
                 for index, layer in enumerate(said.layers))


# What the head of a block of the panels window makes of its band (23/12/2026). Every panel of the window began with a
# band as wide as the page that said « No criterion · Nothing chosen: everything is shown », and the panels that only
# read said, each again, what the filter of the others kept. The band is there while it has something of its own to
# say or to set, as that of the dock (hidden at rest, chosen by the user on 18/12/2026); otherwise the head of the
# block is its title, on one line, with « filtered by … » beside it when other blocks alone filtered its layers: what
# they keep is said once, in the banner of the window.
SHOWN, QUIET, THEIRS = "shown", "quiet", "theirs"
FILTERED_BY = "filtered by « {panel} »"


def filtered_by(said: Said) -> str:
    """The panels that filtered the layers of ``said``, each once, in the order they are named: « Filters, Mixed »."""
    return ", ".join(dict.fromkeys(name for layer in said.layers for name in layer.by if name))


def head(said: Said, chosen: bool = False, relation: bool = False) -> str:
    """``SHOWN``: the band, for a choice (``chosen``: it holds criteria), a filter of its own, or a relation and a
    distance to set (``relation``); ``THEIRS``: no band, the other blocks that filtered its layers named beside its
    title; ``QUIET``: nothing to say, its title alone. A filter of the others that names none is said by the band:
    never a filter with nothing to tell it."""
    if relation or chosen or said.waiting or said.state == CHOSEN:
        return SHOWN
    if not said.filtered:
        return QUIET
    return THEIRS if said.theirs and filtered_by(said) else SHOWN


def by_words(said: Said, translate: Callable[[str], str] = str) -> str:
    """« filtered by « Filters, Mixed » »: beside the title of a block whose band is not shown (``THEIRS``)."""
    return _said(translate, FILTERED_BY, panel=filtered_by(said))


def sentence(said: Said, translate: Callable[[str], str] = str) -> str:
    """The sentence of ``said``, "" when it says nothing."""
    parts = []
    for index, layer in enumerate(said.layers):
        words = WORDS[(said.state if index == 0 else "", bool(layer.total))]
        part = _said(translate, words, count=layer.count, total=layer.total, layer=layer.name)
        if layer.by:  # filtered by another panel: it is named (chosen by the user on 18/12/2026)
            part = _said(translate, ALSO if layer.also else BY, said=part, panel=", ".join(layer.by))
        parts.append(part)
    return " · ".join(parts)
