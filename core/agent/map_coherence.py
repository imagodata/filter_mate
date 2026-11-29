# -*- coding: utf-8 -*-
"""One rule for what the agent adds to a map: where it goes in the layer tree and the colour it starts with.

Plain Python, no QGIS: ``adapters/public_api/map_coherence.py`` reads the layers and applies what is decided here.

The order. A layer is drawn over the ones under it in the tree, so the tree reads like a stack of kinds: points over
lines, lines over polygons, polygons over point clouds and rasters, and what a server draws (a basemap, a WMS image)
at the bottom. A layer the agent adds goes just above the first layer of its own level or of a lower one, so that the
newest layer of a kind is the one on top of its kind, and nothing of a higher level is ever covered by it.

The colour. A vector layer starts as one symbol in a colour of the palette of FilterMate that no visible layer uses
yet (``palettes.colors_for``), in its dark variant when what is under it is dark (a dark basemap, a photograph, a
dark project background), instead of the random colour QGIS gives a new layer.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Mapping, Optional, Sequence, Tuple

from . import palettes

POINT, LINE, POLYGON, CLOUD, RASTER, BACKDROP = range(6)
LEVELS = ("points", "lines", "polygons", "point clouds", "rasters", "basemaps and images")
GEOMETRY_LEVEL = {"point": POINT, "line": LINE, "polygon": POLYGON}
KIND_LEVEL = {"point_cloud": CLOUD, "raster": RASTER}

# A colour that is not at least this far (OKLab distance x 100, palettes.delta_e) from the ones on the map would be
# taken for one of them: 15 is "plainly different" in palettes.py.
DISTINCT = palettes.NORMAL_FLOOR
# Words in the name or the address of a basemap that say what it looks like under the data, in the order they are
# read: a dark map, photographs (bright symbols read on them), then a light map.
DARK_WORDS = ("dark", "night", "noir")
PHOTO_WORDS = ("satellite", "imagery", "ortho", "aerial", "photo", "luchtfoto")
LIGHT_WORDS = ("light", "gray", "grey", "positron", "voyager", "streets", "topo", "plan", "osm", "openstreetmap")
DARK_BACKGROUND_LIGHTNESS = 0.5  # of the background colour of the project (OKLab, 0 to 1), as design_style reads it


def level_of(layer_kind: str, geometry: str = "", drawn_by_service: bool = False) -> Optional[int]:
    """The level of a layer of ``layer_kind`` (vector, raster, point_cloud) whose geometry is point, line or polygon;
    None for what has no place of its own (a table without geometry)."""
    if drawn_by_service:
        return BACKDROP
    if layer_kind == "vector":
        return GEOMETRY_LEVEL.get(geometry)
    if layer_kind == "vector_tile":  # tiles a server draws: a basemap
        return BACKDROP
    return KIND_LEVEL.get(layer_kind, RASTER)  # a mesh, a raster the plugin reads no values of: drawn like a raster


def group_level(levels: Sequence[Optional[int]]) -> Optional[int]:
    """What a group counts as in the tree: the level of its topmost kind."""
    known = [level for level in levels if level is not None]
    return min(known) if known else None


def insert_index(level: int, levels: Sequence[Optional[int]]) -> int:
    """Where a layer of ``level`` goes among the children of one group of the tree, whose levels are ``levels`` (None
    for a child that has none): just above the first child of its level or of a lower one, else last; at the top
    when no child has a level (nothing to compare with: what is not known could hide it)."""
    known = False
    for index, other in enumerate(levels):
        if other is not None:
            known = True
            if other >= level:
                return index
    return len(levels) if known else 0


def in_order(levels: Sequence[Optional[int]]) -> bool:
    """Whether the children whose level is known go from the top level (points) to the bottom one."""
    known = [level for level in levels if level is not None]
    return all(a <= b for a, b in zip(known, known[1:]))


def place_words(above: str, below: str) -> str:
    """Where a layer was put, for the answer of a tool, from the names of its neighbours in the tree (the layer
    above it, the layer below it; "" for none)."""
    if above and below:
        return f"between '{above}' and '{below}'"
    if below:
        return f"at the top, over '{below}'"
    if above:
        return f"at the bottom, under '{above}'"
    return "alone in the tree"


# --- the colour ------------------------------------------------------------------------------------------------------

def lightness(color: str) -> float:
    """Perceived lightness of ``#rrggbb`` (OKLab), 0 (black) to 1 (white); 1 for a text that is no colour."""
    try:
        return palettes.to_oklab(color)[0]
    except palettes.PaletteError:
        return 1.0


def backdrop_variant(backdrops: Sequence[str], background: str = "#ffffff") -> str:
    """``light`` or ``dark``: the variant of palette that reads on what is under the data.

    ``backdrops``: the name and the address of each visible layer a server draws, the one on top first. The first of
    them that says what it looks like decides (an opaque basemap hides the ones under it); when none does, they are
    street maps, light. Without any, the background colour of the project decides."""
    for text in backdrops:
        words = str(text or "").lower()
        for variant, listed in (("dark", DARK_WORDS), ("dark", PHOTO_WORDS), ("light", LIGHT_WORDS)):
            if any(re.search(rf"(?<![a-z]){word}(?![a-z])", words) or (len(word) > 4 and word in words)
                   for word in listed):  # a short word whole ("plan" is not "planet"), a long one anywhere
                return variant
    if backdrops:
        return "light"
    return "dark" if lightness(background) < DARK_BACKGROUND_LIGHTNESS else "light"


def nearest(color: str, used: Sequence[str]) -> float:
    """How far ``color`` is from the closest of ``used`` (OKLab x 100); a large number when none is."""
    distances = []
    for other in used:
        try:
            distances.append(palettes.delta_e(color, other))
        except palettes.PaletteError:
            continue
    return min(distances) if distances else 100.0


def start_colors(used: Sequence[str], variant: str, count: int = 1) -> Tuple[str, ...]:
    """``count`` colours of the palette of FilterMate for a layer that starts, in the order of the palette, each one
    plainly different from ``used`` (the dominant colours already on the map) and from the ones chosen before it; when
    the palette has fewer such colours, the ones farthest from what is used."""
    choices, _palette, _note = palettes.colors_for("categorical", 8, "", variant)
    taken = list(used)
    chosen = []
    for _ in range(count):
        left = [color for color in choices if color not in chosen] or list(choices)
        free = [color for color in left if nearest(color, taken) >= DISTINCT]
        pick = free[0] if free else max(left, key=lambda color: nearest(color, taken))
        chosen.append(pick)
        taken.append(pick)
    return tuple(chosen)


def look_of(geometry: str) -> str:
    """The look design_style gives a layer that starts: polygons tinted with a stroke (they sit on other layers and
    on basemaps), lines and points flat."""
    return "outlined" if geometry == "polygon" else "flat"


# --- how a style is told ---------------------------------------------------------------------------------------------

def style_words(info: Mapping[str, object]) -> str:
    """A style in a few words, for the state of the project and the answer of a tool: ``single #2a78d6``,
    ``categorized by nature (6)``, ``graduated by population (5), labels name``. ``info``: renderer (QGIS name),
    field, classes, color, labels (a field, ``rules``, or empty), opacity."""
    renderer = str(info.get("renderer") or "")
    names = {"singleSymbol": "single", "categorizedSymbol": "categorized", "graduatedSymbol": "graduated",
             "RuleRenderer": "rules", "pointCluster": "cluster", "pointDisplacement": "displaced",
             "heatmapRenderer": "heatmap", "singlebandpseudocolor": "pseudocolor", "singlebandgray": "gray",
             "multibandcolor": "colour image", "hillshade": "hillshade", "paletted": "classes"}
    parts = [names.get(renderer, renderer or "")]
    field, classes = str(info.get("field") or ""), info.get("classes")
    if parts[0] in ("categorized", "graduated") and field:
        parts[0] += f" by {field}" + (f" ({classes})" if classes else "")
    color = str(info.get("color") or "")
    if color and parts[0] in ("single", "rules"):
        parts[0] += f" {color}"
    elif color:
        parts[0] += f", from {color}"
    if info.get("labels"):
        parts.append("labels " + str(info["labels"]))
    opacity = info.get("opacity")
    if isinstance(opacity, (int, float)) and opacity < 1:
        parts.append(f"opacity {opacity:g}")
    return ", ".join(part for part in parts if part)


@dataclass(frozen=True)
class Arranged:
    """What the common rule did for one layer: kept for the answer of the tool."""

    placed: str = ""
    styled: str = ""

    def words(self) -> str:
        return "; ".join(part for part in (f"placed {self.placed}" if self.placed else "",
                                           f"styled {self.styled}" if self.styled else "") if part)
