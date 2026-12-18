"""Read the open project into the description core/modules/profile.py proposes panels from.

Read-only, on the main thread, and bounded: at most ``MAX_LAYERS`` vector layers and ``MAX_FIELDS`` fields a layer;
values are read only from a local layer of at most ``MAX_STAT_FEATURES`` features (the bound of one pass of the
agent's statistics), the smallest layers first, until ``budget`` seconds are spent: what is left is unknown. Nothing
of the project changes: no selection, no filter, no entry written, the project is not marked modified.

What a field is worth (``profile.flaw``) is read with its values: the share of the features without one (NULL, "" or
blanks, in one reading of the attributes of the layer), whether its values are web addresses or blobs of keys and
values (the other tags of OpenStreetMap).
"""
import math
import time

from qgis.core import QgsCoordinateTransform, QgsFeatureRequest, QgsGeometry, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QMetaType

from ...core.modules import profile
from ..agent.agent_widgets import _plain
from ..agent.protected_layers import read_ids
from ..public_api.introspection import MAX_STAT_FEATURES, _rectangle
from ..qgis.native_filter_translation import _geometry_kind
from ..qgis.source_capability_probe import capability_for_layer, feature_count_or_none, stable_key_for_layer
from .store import read_modules

try:
    from ...filtermate_core.domain.stable_key import KNOWN_KEY_NAMES, LOCAL_ONLY_KEY_NAMES, looks_like_key_name
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.stable_key import KNOWN_KEY_NAMES, LOCAL_ONLY_KEY_NAMES, looks_like_key_name

MAX_LAYERS, MAX_FIELDS = 40, 40
BUDGET = 1.5  # seconds of the main thread
# What the fields of one layer are worth, for the agent (``layer_flaws``): the seconds of the main thread, and the most
# features of a layer read for it
FLAW_BUDGET, FLAW_FEATURES = 0.5, 100_000
_CLOCK_EVERY = 1000  # the features read between two looks at the clock
_INTEGERS = (QMetaType.Type.Int, QMetaType.Type.UInt, QMetaType.Type.LongLong, QMetaType.Type.ULongLong)


def _kind(field):
    kind = field.type()
    if kind == QMetaType.Type.Bool:
        return profile.BOOLEAN
    if field.isNumeric():
        return profile.INTEGER if kind in _INTEGERS else profile.REAL
    if field.isDateOrTime():
        return profile.DATE
    return profile.TEXT if kind == QMetaType.Type.QString else profile.OTHER


def _number(value):
    value = _plain(value)
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _technical(name, kind, key, declared, distinct, capped, count):
    """Whether a field looks like a technical identifier: never a value to show or to choose.

    A key of the layer is one unless it is a readable text (a zone code); a field named like a key (``*_id``) too,
    unless it repeats a few values: then it links the layer to another one (a zone id held by every feature).
    """
    lower = name.casefold()
    if name == key or name in declared:
        return kind != profile.TEXT or looks_like_key_name(name)
    if lower in KNOWN_KEY_NAMES or lower in LOCAL_ONLY_KEY_NAMES or lower.startswith(("uuid", "guid")):
        return True
    if looks_like_key_name(name):
        return not (distinct is not None and not capped and count and distinct * 2 <= count)
    return False


def _layers(project, max_layers, only=None):
    """The valid vector layers, in the order of the layer tree, then the others by id; of ``only`` (ids) when given."""
    ordered = [node.layerId() for node in project.layerTreeRoot().findLayers()]
    ordered += sorted(set(project.mapLayers()) - set(ordered))
    if only is not None:
        ordered = [layer_id for layer_id in ordered if layer_id in only]
    layers = [project.mapLayer(layer_id) for layer_id in ordered]
    return [layer for layer in layers if isinstance(layer, QgsVectorLayer) and layer.isValid()][:max_layers]


def _extent(layer, project):
    """The extent in the CRS of the project, or None: no geometry, no feature, a web service, a failed transform."""
    rect = layer.extent()
    if layer.crs().isValid() and project.crs().isValid() and layer.crs() != project.crs():
        try:
            rect = QgsCoordinateTransform(layer.crs(), project.crs(), project).transformBoundingBox(rect)
        except Exception:  # nosec B110 - QgsCsException: an extent that cannot be placed is unknown
            return None
    box = _rectangle(rect)
    return tuple(box) if box else None


def layer_span(layer, project=None):
    """The width and the height of the extent of ``layer`` in metres: in its CRS when it is metric, else in the metric
    CRS of its place FILTERING buffers it in (a UTM zone: core/tasks/initialization_handler.configure_metric_crs);
    None when it cannot be told. With its features, the distance of ``core/modules/ready_duos.near_metres``."""
    project = QgsProject.instance() if project is None else project
    from ...core.geometry.crs_utils import get_optimal_metric_crs, is_geographic_crs, is_metric_crs
    rect, crs = layer.extent(), layer.crs()
    if not _rectangle(rect) or not crs.isValid():
        return None
    if is_geographic_crs(crs) or not is_metric_crs(crs):
        try:
            metric = get_optimal_metric_crs(QgsGeometry.fromRect(rect), crs)
            rect = QgsCoordinateTransform(crs, metric, project).transformBoundingBox(rect)
        except Exception:  # nosec B110 - QgsCsException: a size that cannot be told is unknown
            return None
    size = (rect.width(), rect.height())
    return size if all(math.isfinite(value) and value >= 0 for value in size) else None


def _facts(layer, project, protected, late):
    """What a layer says without reading its features (their extent, the key of a small polygon layer)."""
    capability = capability_for_layer(layer)
    remote = bool(capability is not None and capability.is_remote_service)
    geometry = _geometry_kind(layer) or profile.NONE
    count = None if late else feature_count_or_none(layer)
    count = count if isinstance(count, int) and count >= 0 else None
    extent = span = None
    if not late and not remote and geometry != profile.NONE and count:
        extent, span = _extent(layer, project), layer_span(layer, project)
    # Only a zone needs a key, and proving one reads the field of every feature: read for a small polygon layer only.
    small = geometry == profile.POLYGON and not remote and count is not None and count <= profile.MAX_ZONE_FEATURES
    key = stable_key_for_layer(layer, scan=small and not late)
    fields = layer.fields()
    definition = fields.at(fields.lookupField(key.name)) if key.is_field else None
    try:
        declared = [fields.at(index).name() for index in layer.primaryKeyAttributes()]
    except (RuntimeError, IndexError):
        declared = []
    return dict(layer_id=layer.id(), name=layer.name(), geometry=geometry, feature_count=count, extent=extent,
                span=span, remote=remote, protected=layer.id() in protected, key=key.name if key.is_field else "",
                key_numeric=bool(definition is not None and definition.isNumeric()), declared=declared,
                fields=[dict(name=field.name(), kind=_kind(field), alias=field.alias() or "")
                        for field in list(fields)[:MAX_FIELDS]])


def _empty(value):
    """NULL, "" or blanks: no value."""
    return value is None or isinstance(value, str) and not value.strip()


def _read_values(layer, index, facts):
    """The distinct values of a field (as the values row of a panel reads them), and its bounds when it is a number;
    whether its texts are web addresses (``link``), or blobs of keys and values (``blob``: a technical field)."""
    found = [_plain(value) for value in layer.uniqueValues(index, profile.MAX_ZONE_FEATURES + 3)]
    known = [value for value in found if not _empty(value)]  # "" and blanks are no value, as NULL
    facts.update(distinct=min(len(known), profile.MAX_ZONE_FEATURES), capped=len(known) > profile.MAX_ZONE_FEATURES)
    if len(found) <= profile.MAX_VALUES:
        facts["values"] = tuple(sorted(found, key=lambda value: (value is None, type(value).__name__,
                                                                 value if value is not None else 0)))
    if facts["kind"] in (profile.INTEGER, profile.REAL):
        facts.update(minimum=_number(layer.minimumValue(index)), maximum=_number(layer.maximumValue(index)))
    elif facts["kind"] == profile.TEXT and known:
        facts.update(link=profile.mostly(known, profile.looks_like_link),
                     blob=profile.mostly(known, profile.looks_like_blob))


def _read_empties(layer, facts, deadline, clock):
    """The share of the features of ``layer`` without a value in each field (``null_share``: NULL, "" or blanks), in
    one reading of their attributes without their shapes; nothing once the time is up, rather than a part."""
    names = layer.fields()
    places = [names.lookupField(field["name"]) for field in facts["fields"]]
    request = QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry).setSubsetOfAttributes(
        [place for place in places if place >= 0])
    empties, read = [0] * len(places), 0
    for feature in layer.getFeatures(request):
        if read % _CLOCK_EVERY == 0 and clock() > deadline:
            return
        read += 1
        attributes = feature.attributes()
        for rank, place in enumerate(places):
            if place >= 0 and _empty(_plain(attributes[place])):
                empties[rank] += 1
    for field, empty, place in zip(facts["fields"], empties, places):
        if read and place >= 0:
            field["null_share"] = empty / read


def _field(field, facts):
    """The ``profile.FieldProfile`` of what was read of a field of the layer of ``facts``."""
    own = dict(field)
    blob = own.pop("blob", False)
    return profile.FieldProfile(technical=blob or _technical(
        own["name"], own["kind"], facts["key"], facts["declared"], own.get("distinct"), own.get("capped", False),
        facts["feature_count"]), **own)


def _profiled(facts):
    """The ``profile.LayerProfile`` of what was read of a layer (``_facts``, ``_read_values``, ``_read_empties``)."""
    return profile.LayerProfile(fields=tuple(_field(field, facts) for field in facts["fields"]), **{
        name: value for name, value in facts.items() if name not in ("fields", "declared")})


def read_project(project=None, budget=BUDGET, max_layers=MAX_LAYERS, clock=time.monotonic, only=None):
    """The ``profile.ProjectProfile`` of ``project`` (the open one by default), read within ``budget`` seconds; of the
    layers ``only`` names (their ids) when given."""
    project = QgsProject.instance() if project is None else project
    deadline = clock() + budget
    protected = set(read_ids(project))
    layers, read = [], []
    for layer in _layers(project, max_layers, only):
        try:
            layers.append(_facts(layer, project, protected, late=clock() > deadline))
            read.append(layer)
        except RuntimeError:  # deleted meanwhile
            continue
    # Values: the smallest layers first, so that the time goes to many zones and lists before one big layer.
    readable = sorted((pair for pair in zip(read, layers) if not pair[1]["remote"] and pair[1]["feature_count"]
                       and pair[1]["feature_count"] <= MAX_STAT_FEATURES),
                      key=lambda pair: (pair[1]["feature_count"], pair[1]["layer_id"]))
    for layer, facts in readable:
        names = layer.fields()
        for field in facts["fields"]:
            if clock() > deadline:
                break
            try:
                _read_values(layer, names.lookupField(field["name"]), field)
            except RuntimeError:
                break
        try:
            _read_empties(layer, facts, deadline, clock)
        except RuntimeError:  # deleted meanwhile
            continue
    profiles = [_profiled(facts) for facts in layers]
    relations = []
    for _relation_id, relation in sorted(project.relationManager().relations().items()):
        if relation.isValid():
            relations += [profile.RelationProfile(relation.referencedLayerId(), parent, relation.referencingLayerId(),
                                                  child) for child, parent in relation.fieldPairs().items()]
    return profile.ProjectProfile(tuple(profiles), tuple(relations))


def layer_flaws(layer, project=None, budget=FLAW_BUDGET, clock=time.monotonic):
    """``{field: its flaw}`` (``profile.flaw``: technical, empty, constant, url) of the fields of a local vector layer
    of at most ``FLAW_FEATURES`` features, read as ``read_project`` reads them, within ``budget`` seconds: {} for
    another layer; a field not read in time has none."""
    project = QgsProject.instance() if project is None else project
    deadline = clock() + budget
    if not isinstance(layer, QgsVectorLayer) or not layer.isValid():
        return {}
    facts = _facts(layer, project, (), late=False)
    if facts["remote"] or not facts["feature_count"] or facts["feature_count"] > FLAW_FEATURES:
        return {}
    names = layer.fields()
    for field in facts["fields"]:
        if clock() > deadline:
            break
        _read_values(layer, names.lookupField(field["name"]), field)
    _read_empties(layer, facts, deadline, clock)
    return profile.flaws(_profiled(facts))


# Why the agent cannot put a field in a widget (``field_refusal``), said to the model.
FLAWS_SAID = {profile.TECHNICAL: "is a technical field (an identifier, or keys and values for software)",
              profile.EMPTY: "is empty for most features (NULL, blank)",
              profile.CONSTANT: "has one value for every feature",
              profile.LINK: "holds web addresses: put it in the fields of a record, where it shows as a link"}
WORTH_A_FIELD = ("chart", "values", "range", "pick", "results", "record")  # the widgets a field worth nothing spoils


def field_refusal(layer, kind, field, project=None):
    """Why ``field`` of ``layer`` makes no ``kind`` widget the agent asks for: the words of ``FLAWS_SAID`` and the
    fields worth one, "" when it makes one. A widget made by the user takes the field they chose."""
    if kind not in WORTH_A_FIELD or not field:
        return ""
    flaws = layer_flaws(layer, project)
    found = flaws.get(field, "")
    if not found:
        return ""
    worth = [item.name() for item in layer.fields() if item.name() not in flaws][:6]
    return (f"{field!r} of {layer.name()!r} {FLAWS_SAID[found]}: no {kind} on it."
            + (f" Fields worth one: {', '.join(worth)}." if worth else " No field of this layer is worth one."))


def propose_panels(project=None, limit=profile.DEFAULT_PROPOSALS, current_layer_id="", budget=BUDGET):
    """Panels for the project, as ``profile.propose`` offers them, beside the panels it already has."""
    project = QgsProject.instance() if project is None else project
    return profile.propose(read_project(project, budget), read_modules(project), limit, current_layer_id)
