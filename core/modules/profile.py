"""Panels a project could use, proposed from a plain description of its layers: read-only, deterministic, no model.

The adapter (adapters/modules/project_profile.py) reads the open project into a ``ProjectProfile``; ``propose``
turns it into a few ``Proposal``, and ``to_module`` makes one a panel through the constructors of the model.

Three kinds of panel, in this order:

- ``zones``: nested polygon layers that act as zones (few features, a readable and almost unique label, an extent
  that holds other layers), one spatial filter per level, widest first, each finer level among the targets of the
  levels above it, then the network layers the zones hold;
- ``shared_field``: a field of few values that most layers hold under the same name or alias, or that a relation of
  the project links: one values row per layer, each layer filtered by its own field;
- ``explore``: the richest layer (or the current one): its number of features, a chart of its best categorical field,
  a range on its best numeric field.

Titles and reasons are English, as every text of core/modules: a caller that shows them translates them there,
from ``title_said`` and ``reason_said`` (``worded``).
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import inspect
import json
import math
import re
from typing import Any, Callable, Dict, Iterable, Optional, Sequence, Set, Tuple

from . import icon_choice, kinds, model
from .cross import MAX_TARGETS
from .errors import WidgetError
from .spatial import MULTIPLE
from .widget_types import MAX_BARS, MAX_VALUES

try:
    from ...filtermate_core.domain.cross_filter import quote_identifier
except ImportError:  # standalone evaluation imports core/ as its root, unit tests the repository root
    from filtermate_core.domain.cross_filter import quote_identifier

POINT, LINE, POLYGON, NONE = "point", "line", "polygon", "none"
TEXT, INTEGER, REAL, DATE, BOOLEAN, OTHER = "text", "integer", "real", "date", "boolean", "other"
ZONES, SHARED_FIELD, EXPLORE = "zones", "shared_field", "explore"

DEFAULT_PROPOSALS = 3  # the skill of the agent makes at most three panels unless asked for more
# A list of zones to pick from, not a layer of objects; the adapter reads distinct values up to this many.
MAX_ZONE_FEATURES = 2000
ZONE_RATIO = 2  # a zone layer holds at least one layer with this many times more features than itself
MAX_ZONE_LEVELS = 4  # beyond, a panel of lists is longer than the screen
COVER = 0.5  # the share of a layer's extent inside a zone layer's for the zones to hold it
NEST_COVER = 0.9  # the share of a finer zone layer's extent inside the wider one
LABEL_UNIQUE = 0.9  # the distinct values of a zone label against the zones: "almost unique"
MAX_NULL_SHARE = 0.8  # a field mostly empty says little in a chart, a range or a list of values
SIMILAR = 0.75  # two panels that share this share of their rows (layer, field, kind) are the same proposal
NAME_HINTS = ("name", "nom", "label", "libelle", "lib", "title", "titre")
# Why a field is worth no widget nor a line of a card (``flaw``): an identifier or a blob of keys and values, empty for
# more than MAX_NULL_SHARE of the features (NULL, "" or blanks), one value only, web addresses (shown as a link).
TECHNICAL, EMPTY, CONSTANT, LINK = "technical", "empty", "constant", "url"
# A field beside an identifier that says what kind of identifier it is (osm_type beside osm_id: node, way, relation):
# this many values at most, under the first word of the name of an identifier a software writes (``SOFTWARE_IDS``),
# never of one a database names after its features (building_use beside building_id is a field of the building).
MOST_ID_KINDS = 3
SOFTWARE_IDS = ("osm_id", "osm_way_id", "gml_id", "ogc_fid", "@id")  # the overpass exports write @id, @type, @user
# One value and NULL for this share of the features at least: a yes or no (wheelchair: yes or nothing), no constant
YES_NO_SHARE = 0.05
SHARE_OF_KIND = 0.9  # the values read that look like web addresses, or like blobs, for the field to be one
_LINK = re.compile(r"(?:https?|ftp)://\S+|www\.[^\s.]+\.\S+", re.IGNORECASE)
_HSTORE = re.compile(r'\s*"[^"]*"\s*=>\s*(?:"|NULL\b)')  # what GDAL writes of the other tags of OSM: "key"=>"value"
# The words of a proposal, as ``(message, *values)`` for a caller that translates them (``worded``), as
# ModulesController._words does for the passes of a panel.
ZONES_TITLE, SHARED_TITLE, EXPLORE_TITLE = "Zones", "By {}", "Explore {}"
ZONES_REASON = "{}."
ZONES_NETWORK_REASON = "{} → {} network layers."
ZONES_ONE_NETWORK_REASON = "{} → {} network layer."
SHARED_REASON = "{} layers, each filtered by its own {} field."
EXPLORE_REASON = "{}: number of features."
EXPLORE_CHART_REASON = "{}: number of features, chart of {}."
EXPLORE_RANGE_REASON = "{}: number of features, range of {}."
EXPLORE_BOTH_REASON = "{}: number of features, chart of {}, range of {}."
FEATURES = "Features"  # the title of the stat row of an exploration
MAX_TARGETS_SHOWN = 3  # the targets of a spatial row named in its line (``row_line``), the others counted


@dataclass(frozen=True)
class FieldProfile:
    """What the profile knows of a field; None is unknown (not read, or the time was up).

    ``distinct`` counts the distinct values read, neither NULL nor blank; when ``capped`` there are more than that.
    ``values`` are the distinct values (None for NULL) when there are at most ``MAX_VALUES`` of them. ``null_share``:
    the share of the features without a value (NULL, "" or blanks). ``technical`` says the field looks like a technical
    identifier (a key, a uuid) or holds blobs of keys and values, never a value to show or choose; ``link`` that its
    values are web addresses.
    """

    name: str
    kind: str = OTHER
    alias: str = ""
    distinct: Optional[int] = None
    capped: bool = False
    values: Optional[Tuple[Any, ...]] = None
    null_share: Optional[float] = None
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    technical: bool = False
    link: bool = False


@dataclass(frozen=True)
class LayerProfile:
    """A vector layer. ``extent`` is ``(xmin, ymin, xmax, ymax)`` in the CRS of the project, None when unknown.

    ``remote``: a web service, never the source of a filter. ``protected``: protected from the agent, never filtered by
    a proposal. ``key``: the unique key field a spatial filter lists the features by ("" for none). ``span``: the width
    and the height of its extent in metres, whatever its CRS; None when unknown. ``filtered``: it had a filter when it
    was read, its values are those the filter left. ``count_guessed``: ``feature_count`` is an estimate of its
    database.
    """

    layer_id: str
    name: str
    geometry: str = NONE
    feature_count: Optional[int] = None
    extent: Optional[Tuple[float, float, float, float]] = None
    remote: bool = False
    protected: bool = False
    key: str = ""
    key_numeric: bool = True
    fields: Tuple[FieldProfile, ...] = ()
    span: Optional[Tuple[float, float]] = None
    filtered: bool = False
    count_guessed: bool = False


@dataclass(frozen=True)
class RelationProfile:
    """A relation of the project: ``child_field`` of the child layer refers to ``parent_field`` of the parent."""

    parent_id: str
    parent_field: str
    child_id: str
    child_field: str


@dataclass(frozen=True)
class ProjectProfile:
    layers: Tuple[LayerProfile, ...] = ()
    relations: Tuple[RelationProfile, ...] = ()


@dataclass(frozen=True)
class Proposal:
    """A panel to offer. ``rows``: ``{kind, layer_id, layer_name, field, title, options}``, ``options`` being the
    arguments of the constructor of the kind (``kinds.get(kind).make``). ``auto``: the panel filters by itself
    when a choice changes; a choice only selects otherwise, and Filter filters (asked on 17/12/2026). ``title_said`` and
    ``reason_said``: ``(message, *values)`` of ``title`` and ``reason``."""

    kind: str
    title: str
    reason: str
    rows: Tuple[Dict[str, Any], ...]
    auto: bool = False
    title_said: Tuple[Any, ...] = ()
    reason_said: Tuple[Any, ...] = ()


@dataclass(frozen=True)
class Proposals:
    """The proposals, best first; ``reason`` says why there is none (empty otherwise)."""

    proposals: Tuple[Proposal, ...]
    reason: str = ""


def _say(said, words=None):
    """The text of ``(message, *values)``, the message through ``words`` when given; the English one when the words
    lost a place for a value."""
    message, *values = said
    try:
        return (words(message) if words is not None else message).format(*values)
    except (IndexError, KeyError, ValueError):
        return message.format(*values)


def _title_of(said, words=None):
    return _say(said, words)[:model.MAX_TITLE].rstrip()


def _proposal(kind, title, reason, rows):
    return Proposal(kind, _title_of(title), _say(reason), tuple(rows), title_said=title, reason_said=reason)


def worded(proposal: Proposal, words: Callable[[str], str]) -> Proposal:
    """``proposal`` in other words: its title, its reason and the title of its stat row, each message through
    ``words`` (a translation). A proposal without its messages is left as it is."""
    if not proposal.title_said or not proposal.reason_said:
        return proposal
    rows = tuple(dict(spec, title=words(FEATURES)) if spec["kind"] == "stat" and spec["title"] == FEATURES else spec
                 for spec in proposal.rows)
    return replace(proposal, title=_title_of(proposal.title_said, words) or proposal.title,
                   reason=_say(proposal.reason_said, words), rows=rows)


def row_line(spec: Dict[str, Any]) -> str:
    """One line for a row of a proposal: its kind, its layer and field, the targets of a spatial row."""
    line = f"{spec['kind']}: {spec['layer_name']}" + (f".{spec['field']}" if spec.get("field") else "")
    options = spec.get("options", {})
    if spec["kind"] == "stat":
        line += f" {options.get('aggregate', 'count')}"
    targets = [target["layer_name"] for target in options.get("targets", ())]
    if targets:
        line += " → " + ", ".join(targets[:MAX_TARGETS_SHOWN]) + (
            f" (+{len(targets) - MAX_TARGETS_SHOWN})" if len(targets) > MAX_TARGETS_SHOWN else "")
    return line


def layers_of(proposal: Proposal) -> Set[str]:
    """The ids of the layers the rows of ``proposal`` read or filter."""
    return ({spec["layer_id"] for spec in proposal.rows}
            | {target["layer_id"] for spec in proposal.rows for target in spec.get("options", {}).get("targets", ())})


def already_there(proposal: Proposal, modules: Sequence[Dict[str, Any]]) -> bool:
    """Whether a panel of ``modules`` is the panel of ``proposal`` (as ``propose`` leaves it out)."""
    rows = _signature(proposal.rows)
    return any(_similar(rows, _signature(model.widget_rows(module.get("rows", ())))) for module in modules)


def _base(spec, row_id):
    return dict(id=row_id, kind=spec["kind"], layer_id=spec["layer_id"], layer_name=spec["layer_name"],
                field=spec["field"], title=spec["title"], show_title=True)


def _row(kind, layer, field="", title="", **options):
    """A row spec, or None when its constructor refuses it (a range whose bounds round to one number...)."""
    spec = dict(kind=kind, layer_id=layer.layer_id, layer_name=layer.name, field=field, title=title or layer.name,
                options=options)
    try:
        kinds.get(kind).make(_base(spec, "m1.w1"), **options)
    except WidgetError:
        return None
    return spec


def to_module(proposal: Proposal, modules: Sequence[Dict[str, Any]] = (), retired: Iterable[str] = ()
              ) -> Dict[str, Any]:
    """The panel of ``proposal``, with an id free among ``modules`` and none of ``retired`` (``model.make_module``), as
    the model cleans it.

    Raises:
        model.ModuleError: ``modules`` already holds ``model.MAX_MODULES`` panels.
    """
    options = {}
    if "auto" in inspect.signature(model.make_module).parameters:  # the option comes with another change
        options["auto"] = proposal.auto
    tab = model.make_module(modules, proposal.title, retired=retired, **options)
    for spec in proposal.rows:
        tab["rows"].append(kinds.get(spec["kind"]).make(_base(spec, model.new_row_id(tab)), **spec["options"]))
    # Its subject, as a panel the agent makes (22/12/2026), unless a tab beside it has that icon (23/12/2026, B1)
    tab["icon"] = icon_choice.panel_icon(tab, tab["icon"], icon_choice.siblings(modules, tab["id"]))
    return model.with_module(modules, tab)[-1]


def _box(layer):
    """The extent of a layer with geometry, or None: unknown, inverted or not finite."""
    box = layer.extent
    if layer.geometry not in (POINT, LINE, POLYGON) or box is None or len(box) != 4:
        return None
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) for value in box):
        return None
    return tuple(float(value) for value in box) if box[0] <= box[2] and box[1] <= box[3] else None


def _area(box):
    return (box[2] - box[0]) * (box[3] - box[1])


def _inside(inner, outer):
    """The share of the extent ``inner`` that lies in ``outer``; along its length for points in a row, 1 for a
    point inside."""
    width, height = inner[2] - inner[0], inner[3] - inner[1]
    across = min(inner[2], outer[2]) - max(inner[0], outer[0])
    up = min(inner[3], outer[3]) - max(inner[1], outer[1])
    if across < 0 or up < 0:
        return 0.0
    if width > 0 and height > 0:
        return across * up / (width * height)
    if width > 0 or height > 0:
        return across / width if width > 0 else up / height
    return 1.0


def _readable(field):
    return not field.technical and not field.link and (field.null_share is None or field.null_share <= MAX_NULL_SHARE)


def looks_like_link(value: Any) -> bool:
    """Whether ``value`` is a web address: « https://www.google.com/maps/search/?api=1&query=… », « www.site.fr »."""
    return isinstance(value, str) and _LINK.fullmatch(value.strip()) is not None


def looks_like_blob(value: Any) -> bool:
    """Whether ``value`` is a text of keys and values, never read by someone: the other tags GDAL writes of an
    OpenStreetMap feature (« "check_date"=>"2025-10-16","cuisine"=>"pizza" »), a JSON object or list."""
    if not isinstance(value, str):
        return False
    text = value.strip()
    if _HSTORE.match(text):
        return True
    if text[:1] not in ("{", "[") or text[-1:] not in ("}", "]"):
        return False
    try:
        return isinstance(json.loads(text), (dict, list))
    except ValueError:
        return False


def mostly(values: Sequence[Any], test: Callable[[Any], bool]) -> bool:
    """Whether the texts among ``values`` (the distinct ones read), blanks left out, pass ``test`` for the most part
    (``SHARE_OF_KIND``): a field of web addresses, or of blobs."""
    texts = [value for value in values if isinstance(value, str) and value.strip()]
    return bool(texts) and sum(1 for value in texts if test(value)) >= SHARE_OF_KIND * len(texts)


def _first_word(name: str) -> str:
    lower = name.casefold()
    if lower.startswith("@"):
        return "@"
    words = lower.split("_")
    return words[0] if len(words) > 1 else ""


def _beside_key(field: FieldProfile, layer: LayerProfile) -> bool:
    """Whether ``field`` says what kind of identifier another one is: ``osm_type`` (node, way, relation) beside
    ``osm_id``, an identifier a software writes (``SOFTWARE_IDS``) each feature has its own value of. A field of a few
    values under the first word of its name; not a field of the feature."""
    word = _first_word(field.name)
    if (not word or field.kind not in (TEXT, INTEGER) or field.distinct is None or field.capped
            or field.distinct > MOST_ID_KINDS or field.name.casefold() in SOFTWARE_IDS):
        return False
    return any(other is not field and other.technical and other.name.casefold() in SOFTWARE_IDS
               and _first_word(other.name) == word
               and (other.capped or other.distinct is not None and other.distinct == layer.feature_count)
               for other in layer.fields)


def _measured(layer: Optional[LayerProfile]) -> bool:
    """Whether the values read of ``layer`` tell those of the whole layer: read without a filter, of two features at
    least. A layer filtered, or of one feature, has each of its fields of one value; empty, maybe, there only."""
    return layer is None or not layer.filtered and (layer.feature_count or 0) >= 2


def flaw(field: FieldProfile, layer: Optional[LayerProfile] = None) -> str:
    """Why ``field`` is worth no widget, no list, no label, no line of a card: ``TECHNICAL`` (an identifier, a blob of
    keys and values, what kind of identifier another field is), ``EMPTY`` (NULL, "" or blanks for more than
    ``MAX_NULL_SHARE`` of the features), ``CONSTANT`` (one value), ``LINK`` (web addresses: never a chart nor a label,
    a link in a card); "" when it is worth one. What was not read (the time was up) is no flaw.

    One rule for any source: an OpenStreetMap extract has each of them (``fid`` and ``osm_id``, ``osm_type`` beside it,
    ``other_tags``, a photo for 2 % of the features, an address on Google Maps).

    ``EMPTY`` and ``CONSTANT`` are told of a layer read whole only (``_measured``): a filter or a feature alone says
    nothing of the field. One value with NULL for ``YES_NO_SHARE`` of the features or more is a yes or no.

    Args:
        layer: Its layer, to read the other fields: without it, a field beside an identifier is not told.
    """
    if field.technical or layer is not None and _beside_key(field, layer):
        return TECHNICAL
    if _measured(layer):
        if field.null_share is not None and field.null_share > MAX_NULL_SHARE or field.distinct == 0:
            return EMPTY
        if field.distinct == 1 and not field.capped and (field.null_share or 0.0) < YES_NO_SHARE:
            return CONSTANT
    return LINK if field.link else ""


def flaws(layer: LayerProfile) -> Dict[str, str]:
    """``{field: its flaw}`` of the fields of ``layer`` that have one (``flaw``)."""
    return {item.name: found for item in layer.fields for found in (flaw(item, layer),) if found}


def _name(field):
    return field.alias or field.name


def _label(layer):
    """The field a zone is known by: text, not technical, almost unique; a unique one first, then one named
    like a name, then in the order of the layer."""
    count = layer.feature_count
    labels = [(field.distinct < count, not any(hint in field.name.casefold() for hint in NAME_HINTS), index, field)
              for index, field in enumerate(layer.fields)
              if field.kind == TEXT and _readable(field) and field.distinct is not None
              and (field.capped or field.distinct >= LABEL_UNIQUE * count)]
    return min(labels, key=lambda item: item[:3])[3] if labels else None


def _holds(zone, box, layer, other_box):
    return layer is not zone and other_box is not None and _inside(other_box, box) >= COVER


def _zones(layers):
    """The proposal of nested zones, or None."""
    boxes = {layer.layer_id: _box(layer) for layer in layers}
    candidates = []
    for layer in layers:
        box, count = boxes[layer.layer_id], layer.feature_count
        if (layer.geometry != POLYGON or layer.remote or layer.protected or not layer.key or box is None
                or _area(box) <= 0 or count is None or not 2 <= count <= MAX_ZONE_FEATURES):
            continue
        label = _label(layer)
        # Zones hold objects: a layer they cover with many more features than they have.
        if label is not None and any(_holds(layer, box, other, boxes[other.layer_id])
                                     and (other.feature_count or 0) >= ZONE_RATIO * count for other in layers):
            candidates.append((layer, label))
    if not candidates:
        return None
    # From the fewest zones to the most: a finer level comes after the wider one it lies in.
    candidates.sort(key=lambda item: (item[0].feature_count, -_area(boxes[item[0].layer_id]),
                                      item[0].name.casefold(), item[0].layer_id))
    chains = []
    for index, (layer, _label_field) in enumerate(candidates):
        box = boxes[layer.layer_id]
        below = [chains[earlier] for earlier, (wider, _) in enumerate(candidates[:index])
                 if wider.feature_count < layer.feature_count
                 and _inside(box, boxes[wider.layer_id]) >= NEST_COVER and len(chains[earlier]) < MAX_ZONE_LEVELS]
        chains.append(max(below, key=len, default=[]) + [index])  # max keeps the first of the longest
    chain = [candidates[index] for index in max(chains, key=len)]
    zone_ids = {layer.layer_id for layer, _ in chain}
    rows, held = [], 0
    for level, (layer, label) in enumerate(chain):
        box = boxes[layer.layer_id]
        network = sorted((other for other in layers if other.layer_id not in zone_ids and not other.protected
                          and _holds(layer, box, other, boxes[other.layer_id])),
                         key=lambda other: (other.feature_count is None, -(other.feature_count or 0),
                                            other.name.casefold(), other.layer_id))
        if level == 0:
            held = len(network)
        # Lines and polygons are tested by their point on surface: nested zones share their edges, and a cable that
        # crosses a boundary would belong to two zones.
        targets = [dict(layer_id=other.layer_id, layer_name=other.name, centroid=other.geometry != POINT)
                   for other in [finer for finer, _ in chain[level + 1:]] + network][:MAX_TARGETS]
        if targets:
            row = _row("spatial", layer, title=layer.name, mode=MULTIPLE, expression=quote_identifier(label.name),
                       key=layer.key, key_numeric=layer.key_numeric, targets=targets,
                       settings=dict(geometric_predicates=["Intersect"]))
            if row is not None:
                rows.append(row)
    if not rows or rows[0]["layer_id"] != chain[0][0].layer_id:
        return None
    path = " → ".join(layer.name for layer, _ in chain)
    said = ((ZONES_NETWORK_REASON if held != 1 else ZONES_ONE_NETWORK_REASON), path, held) if held else (
        ZONES_REASON, path)
    return _proposal(ZONES, (ZONES_TITLE,), said, rows)


def _choosable(field):
    """A field a list of values can filter: few values, all read, not an identifier."""
    return (field.kind in (TEXT, INTEGER, BOOLEAN, DATE) and _readable(field) and field.values is not None
            and field.distinct is not None and not field.capped and 2 <= field.distinct <= MAX_VALUES)


class _Groups:
    """Union-find over fields, names and relations."""

    def __init__(self):
        self.parent = {}

    def find(self, node):
        self.parent.setdefault(node, node)
        while self.parent[node] != node:
            self.parent[node] = self.parent[self.parent[node]]
            node = self.parent[node]
        return node

    def union(self, one, other):
        self.parent[self.find(one)] = self.find(other)


def _shared(layers, relations):
    """The proposals of fields shared between layers, best first."""
    usable = [layer for layer in layers if not layer.remote and not layer.protected and layer.fields]
    groups, members = _Groups(), []
    for layer in usable:
        for index, field in enumerate(layer.fields):
            if _choosable(field):
                node = ("field", layer.layer_id, field.name)
                for name in {field.name, field.alias} - {""}:
                    groups.union(node, ("name", name.casefold()))
                members.append((layer, index, field, node))
    for relation in relations:
        link = ("relation", relation.parent_id, relation.parent_field)
        groups.union(("field", relation.parent_id, relation.parent_field), link)
        groups.union(("field", relation.child_id, relation.child_field), link)
    linked = {groups.find(node) for node in list(groups.parent) if node[0] == "relation"}
    found: Dict[Any, Dict[str, Tuple[int, Any, Any]]] = {}
    for layer, index, field, node in members:
        by_layer = found.setdefault(groups.find(node), {})
        if layer.layer_id not in by_layer:  # the first field of the layer in the group
            by_layer[layer.layer_id] = (index, layer, field)
    proposals = []
    for root, by_layer in found.items():
        # "Most layers": more than half of those that have fields; a relation of the project is enough by itself.
        if len(by_layer) < 2 or (root not in linked and len(by_layer) * 2 <= len(usable)):
            continue
        names = sorted({field.name for _, _, field in by_layer.values()},
                       key=lambda name: (-sum(field.name == name for _, _, field in by_layer.values()), name.casefold(),
                                         name))
        ordered = sorted(by_layer.values(), key=lambda item: (item[1].feature_count is None,
                                                              -(item[1].feature_count or 0),
                                                              item[1].name.casefold(), item[1].layer_id))
        rows = [row for row in (_row("values", layer, field.name, layer.name, values=list(field.values))
                                for _, layer, field in ordered) if row is not None][:model.MAX_ROWS]
        if len(rows) >= 2:
            proposals.append(((-len(rows), root not in linked, names[0].casefold(), names[0]),
                              _proposal(SHARED_FIELD, (SHARED_TITLE, names[0]), (SHARED_REASON, len(rows), names[0]),
                                        rows)))
    return [proposal for _, proposal in sorted(proposals, key=lambda item: item[0])]


def _chart_fields(layer):
    """The categorical fields, best first: 3 to MAX_BARS values (the more the better: one bar each), then up to
    MAX_VALUES (the fewer the better: the others share a bar), and two values last (a yes or no says little)."""
    fields = []
    for index, field in enumerate(layer.fields):
        if (field.kind in (TEXT, INTEGER, BOOLEAN) and _readable(field) and field.distinct is not None
                and not field.capped and 2 <= field.distinct <= MAX_VALUES):
            distinct = field.distinct
            rank = (0, -distinct) if 3 <= distinct <= MAX_BARS else (1, distinct) if distinct > MAX_BARS else (2, 0)
            fields.append((rank + (index,), field))
    return [field for _, field in sorted(fields, key=lambda item: item[0])]


def _range_fields(layer):
    """The best numeric fields: not constant, not codes (an integer of a few values is a category), the most values
    first."""
    fields = []
    for index, field in enumerate(layer.fields):
        if field.kind not in (INTEGER, REAL) or not _readable(field) or field.minimum is None or field.maximum is None:
            continue
        if not field.minimum < field.maximum or field.distinct is not None and field.distinct < 2:
            continue
        if field.kind == INTEGER and field.distinct is not None and not field.capped and field.distinct <= MAX_BARS:
            continue
        values = math.inf if field.distinct is None or field.capped else field.distinct
        fields.append(((-values, index), field))
    return [field for _, field in sorted(fields, key=lambda item: item[0])]


def _explore_rows(layer):
    chart = next((row for row in (_row("chart", layer, field.name, _name(field), numeric=False)
                                  for field in _chart_fields(layer)) if row is not None), None)
    span = None
    if not layer.protected:
        span = next((row for row in (_row("range", layer, field.name, _name(field), minimum=field.minimum,
                                          maximum=field.maximum, integer=field.kind == INTEGER)
                                     for field in _range_fields(layer)) if row is not None), None)
    return chart, span


def _explore(layers, current_layer_id):
    """The proposal to explore the current layer, else the layer with the most features that has fields to show."""
    found = []
    for layer in layers:
        if layer.remote:
            continue
        chart, span = _explore_rows(layer)
        if chart or span:
            found.append(((layer.layer_id != current_layer_id, layer.feature_count is None,
                           -(layer.feature_count or 0), -(bool(chart) + bool(span)), layer.name.casefold(),
                           layer.layer_id), layer, chart, span))
    if not found:
        return None
    _, layer, chart, span = min(found, key=lambda item: item[0])
    rows = [_row("stat", layer, title=FEATURES, aggregate="count")] + [row for row in (chart, span) if row]
    reason = ((EXPLORE_BOTH_REASON, layer.name, chart["title"], span["title"]) if chart and span else
              (EXPLORE_CHART_REASON, layer.name, chart["title"]) if chart else
              (EXPLORE_RANGE_REASON, layer.name, span["title"]) if span else (EXPLORE_REASON, layer.name))
    return _proposal(EXPLORE, (EXPLORE_TITLE, layer.name), reason, rows)


def _signature(rows):
    return {("spatial" if row.get("kind") == "cross" else row.get("kind"), row.get("layer_id"), row.get("field", ""))
            for row in rows}


def _similar(one, other):
    return bool(one) and bool(other) and len(one & other) >= SIMILAR * min(len(one), len(other))


def propose(project: ProjectProfile, modules: Sequence[Dict[str, Any]] = (), limit: int = DEFAULT_PROPOSALS,
            current_layer_id: str = "") -> Proposals:
    """Propose panels for ``project``, best first.

    Args:
        project: The layers and relations of the project.
        modules: The panels the project has: they take room among ``model.MAX_MODULES`` and are not proposed again.
        limit: The most proposals wanted.
        current_layer_id: The layer the user works on: the one to explore when it has fields to show.

    Returns:
        At most ``limit`` proposals, and never more than the project can still hold; none with a reason.
    """
    room = min(limit, model.MAX_MODULES - len(modules))
    if room <= 0:
        return Proposals((), f"The project already has {model.MAX_MODULES} panels." if limit > 0 else
                         "No panel was asked for.")
    layers = list(project.layers)
    if not layers:
        return Proposals((), "The project has no vector layer to make a panel from.")
    shared = _shared(layers, project.relations)
    candidates = [_zones(layers)] + shared[:1] + [_explore(layers, current_layer_id)] + shared[1:]
    candidates = [proposal for proposal in candidates if proposal is not None]
    if not candidates:
        return Proposals((), "No layer has nested zones, a field of few values shared with other layers, or fields "
                             "to chart: there is no panel to propose.")
    taken = [_signature(model.widget_rows(module.get("rows", ()))) for module in modules]
    chosen = []
    for proposal in candidates:
        rows = _signature(proposal.rows)
        if not any(_similar(rows, other) for other in taken):
            chosen.append(proposal)
            taken.append(rows)
    if not chosen:
        return Proposals((), "The panels this project would get are already there.")
    return Proposals(tuple(chosen[:room]))
