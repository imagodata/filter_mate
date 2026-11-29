# -*- coding: utf-8 -*-
"""What the agent offers after a request that changed the map: one to three improvements, applied by none.

Plain Python, no QGIS. The caller reads the layers and the CRS (``adapters/public_api/map_coherence.advice_rows``) and
shows each suggestion as a button under the last answer of the chat; a click sends the matching request, which runs in
the mode the user picked, as any other. Nothing here changes the project.

Four kinds, in this order, each offered once in a conversation (``offered``):

* ``crs``: the CRS of the map is the one of a web basemap or of degrees, and ``suggest_crs`` has a better one for the
  data in view;
* ``order``: the layers of the tree are not in the order of their kinds (points over lines over polygons over rasters,
  basemaps last);
* ``labels``: a layer added by the request holds a few features, has a field of names and shows no label;
* ``clash``: two layers shown are drawn in the same colour.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Collection, List, Mapping, Optional, Sequence, Tuple

from . import map_coherence, palettes

MAX_SUGGESTIONS = 3
MAX_LABELED = 300  # features: labels on more of them are a clutter (the cartography skill says a few hundred)
SAME_COLOR = 8.0  # OKLab distance x 100 under which two colours are taken for one (palettes.delta_e: "alike" is 2)
NAME_FIELDS = ("name", "nom", "label", "libelle", "title", "toponyme", "designation")

CRS, ORDER, LABELS, CLASH = "crs", "order", "labels", "clash"


@dataclass(frozen=True)
class Suggestion:
    """One thing to offer: ``kind``, the names it is about, and a value (the CRS, the field). ``key`` says it once."""

    kind: str
    key: str
    names: Tuple[str, ...] = ()
    value: str = ""
    ids: Tuple[str, ...] = ()  # the layers it is about: a click checks they are still there


def name_field(fields: Sequence[str]) -> str:
    """The field of a layer that holds the names of its features, "" when none looks like it."""
    lowered = {str(field).lower(): str(field) for field in fields}
    return next((lowered[name] for name in NAME_FIELDS if name in lowered), "")


def _shown(rows: Sequence[Mapping]) -> List[Mapping]:
    return [row for row in rows if row.get("visible", True) is not False]


def disordered(rows: Sequence[Mapping]) -> bool:
    """Whether the layers shown at the top of the tree are not in the order of their kinds."""
    levels = [map_coherence.level_of(str(row.get("layer_kind") or ""), str(row.get("geometry") or ""),
                                     bool(row.get("backdrop"))) for row in _shown(rows)
              if not row.get("group")]
    return not map_coherence.in_order(levels)


def _clashing(rows: Sequence[Mapping]) -> Optional[Tuple[Mapping, Mapping]]:
    # One symbol each: the colour of a category or a class is one of many, and the same palette is not a clash.
    colored = [row for row in _shown(rows) if row.get("layer_kind") == "vector" and row.get("color")
               and row.get("single", True)]
    for index, first in enumerate(colored):
        for second in colored[index + 1:]:
            try:
                alike = palettes.delta_e(str(first["color"]), str(second["color"])) < SAME_COLOR
            except palettes.PaletteError:
                continue
            if alike:
                return first, second
    return None


def suggestions(rows: Sequence[Mapping], crs: Optional[Mapping] = None, added: Collection[str] = (),
                offered: Collection[str] = (), custom_order: bool = False) -> List[Suggestion]:
    """The improvements worth offering for ``rows`` (the layers, top of the tree first: layer_id, name, layer_kind,
    geometry, visible, group, feature_count, color, labels, name_field, backdrop), the CRS ``suggest_crs`` found
    better (``crs`` and ``name``; None when the map's is fine), and the ids of the layers the request ``added``;
    without the keys already ``offered``. ``custom_order``: the user set an order of drawing of their own in QGIS, so
    the order of the tree says nothing of what covers what and no order is suggested."""
    found: List[Suggestion] = []

    def offer(suggestion: Suggestion) -> None:
        if suggestion.key not in offered and len(found) < MAX_SUGGESTIONS:
            found.append(suggestion)

    if crs and crs.get("crs"):
        offer(Suggestion(CRS, f"crs:{crs['crs']}", (str(crs.get("name") or crs["crs"]),), str(crs["crs"])))
    if disordered(rows) and not custom_order:
        offer(Suggestion(ORDER, "order"))
    for row in _shown(rows):
        count = row.get("feature_count")
        if (row.get("layer_id") in added and row.get("layer_kind") == "vector" and not row.get("labels")
                and row.get("name_field") and isinstance(count, int) and 0 < count <= MAX_LABELED):
            offer(Suggestion(LABELS, f"labels:{row['layer_id']}", (str(row.get("name", "")),),
                             str(row["name_field"]), (str(row["layer_id"]),)))
            break
    pair = _clashing(rows)
    if pair is not None:
        offer(Suggestion(CLASH, f"clash:{pair[0].get('layer_id')}:{pair[1].get('layer_id')}",
                         (str(pair[0].get("name", "")), str(pair[1].get("name", ""))),
                         ids=(str(pair[0].get("layer_id")), str(pair[1].get("layer_id")))))
    return found
