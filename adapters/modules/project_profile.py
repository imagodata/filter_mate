"""Read the open project into the description core/modules/profile.py proposes panels from.

Read-only, on the main thread, and bounded: at most ``MAX_LAYERS`` vector layers and ``MAX_FIELDS`` fields a layer;
values are read only from a local layer of at most ``MAX_STAT_FEATURES`` features (the bound of one pass of the
agent's statistics), the smallest layers first, until ``budget`` seconds are spent: what is left is unknown. Nothing
of the project changes: no selection, no filter, no entry written, the project is not marked modified.

What a field is worth (``profile.flaw``) is read with its values: the share of the features without one (NULL, "" or
blanks, in one reading of the attributes of at most ``EMPTIES_SAMPLE`` features), whether its values are web addresses
or blobs of keys and values (the other tags of OpenStreetMap).
"""
import dataclasses
import logging
import math
import os
import time

from qgis.core import (QgsCoordinateTransform, QgsDataSourceUri, QgsFeatureRequest, QgsGeometry, QgsProject,
                       QgsVectorLayer)
from qgis.PyQt.QtCore import QMetaType

from ...core.modules import profile, widget_fit as fitting
from ..agent.agent_widgets import _plain
from ..agent.protected_layers import read_ids
from ..public_api.introspection import MAX_READ_FIELDS, MAX_STAT_FEATURES, _rectangle
from ..qgis.native_filter_translation import _geometry_kind
from ..qgis.source_capability_probe import capability_for_layer, feature_count_or_none, stable_key_for_layer
from .store import read_modules

try:
    from ...filtermate_core.domain.stable_key import KNOWN_KEY_NAMES, LOCAL_ONLY_KEY_NAMES, looks_like_key_name
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.stable_key import KNOWN_KEY_NAMES, LOCAL_ONLY_KEY_NAMES, looks_like_key_name

logger = logging.getLogger("FilterMate.Modules")

MAX_LAYERS, MAX_FIELDS = 40, MAX_READ_FIELDS
BUDGET = 1.5  # seconds of the main thread
# What the fields of one layer are worth, for the agent (``layer_flaws``): the seconds of the main thread, and the most
# features of a layer whose values are read for it; beyond, its fields are told by their names only
FLAW_BUDGET, FLAW_FEATURES = 0.5, 100_000
# The features read for the share of those without a value: the first ones, enough to tell a field mostly empty, and
# a big layer leaves its time to the next ones
EMPTIES_SAMPLE = 5000
_CLOCK_EVERY = 1000  # the features read between two looks at the clock
# How long a reading is kept, in seconds. A file says when it was written (``_written``); of a table of a server nothing
# cheap tells that its data was changed outside QGIS with the same count of features (PostgreSQL: any sign of it is one
# more query, or one more right): the age bounds it.
READ_MAX_AGE = 300.0
# A field that is technical by its name alone, whatever its values (a layer too big to read them)
_TECHNICAL_NAMES = tuple(KNOWN_KEY_NAMES) + tuple(LOCAL_ONLY_KEY_NAMES) + profile.SOFTWARE_IDS
_INTEGERS = (QMetaType.Type.Int, QMetaType.Type.UInt, QMetaType.Type.LongLong, QMetaType.Type.ULongLong)


def _kind(field):
    kind = field.type()
    if kind == QMetaType.Type.Bool:
        return profile.BOOLEAN
    if field.isNumeric():
        return profile.INTEGER if kind in _INTEGERS else profile.REAL
    if field.isDateOrTime():
        return profile.OTHER if kind == QMetaType.Type.QTime else profile.DATE  # an hour alone is no day of a period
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
    """The width and the height of the extent of ``layer`` in metres: in its CRS when it is in true metres, else in
    the UTM zone of its place (degrees, feet, kilometres, Web Mercator: ``measures.needs_metric_crs``); None when it
    cannot be told. With its features, the distance of ``core/modules/ready_duos.near_metres``."""
    project = QgsProject.instance() if project is None else project
    from ...core.geometry.crs_utils import get_optimal_metric_crs
    from ..public_api.measures import needs_metric_crs
    rect, crs = layer.extent(), layer.crs()
    if not _rectangle(rect) or not crs.isValid():
        return None
    if needs_metric_crs(crs):
        try:
            metric = get_optimal_metric_crs(QgsGeometry.fromRect(rect), crs)
            rect = QgsCoordinateTransform(crs, metric, project).transformBoundingBox(rect)
        except Exception:  # nosec B110 - QgsCsException: a size that cannot be told is unknown
            return None
    size = (rect.width(), rect.height())
    return size if all(math.isfinite(value) and value >= 0 for value in size) else None


def _count_guessed(layer):
    """Whether featureCount() of ``layer`` is what PostgreSQL only guesses (estimatedmetadata)."""
    try:
        return layer.providerType() == "postgres" and QgsDataSourceUri(layer.source()).useEstimatedMetadata()
    except (AttributeError, RuntimeError):  # a stand-in, a layer deleted meanwhile
        return False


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
    subset = layer.subsetString()
    return dict(layer_id=layer.id(), name=layer.name(), geometry=geometry, feature_count=count, extent=extent,
                span=span, filtered=isinstance(subset, str) and bool(subset.strip()), remote=remote,
                count_guessed=_count_guessed(layer), protected=layer.id() in protected,
                key=key.name if key.is_field else "",
                key_numeric=bool(definition is not None and definition.isNumeric()), declared=declared,
                fields=[dict(name=field.name(), kind=_kind(field), alias=field.alias() or "")
                        for field in list(fields)[:MAX_FIELDS]])


def _empty(value):
    """NULL, "" or blanks: no value."""
    return value is None or isinstance(value, str) and not value.strip()


def _read_values(layer, index, facts):
    """The distinct values of a field (as the values row of a panel reads them), and its bounds when it is a number;
    whether its texts are web addresses (``link``), or blobs of keys and values (``blob``: a technical field).

    A field of maps or lists (json, hstore, an array) is one of those blobs, its values not read: QGIS hands the
    distinct values as a Python set, and raises ``SystemError`` for a dict or a list (21/12/2026: ``propose_panels``
    failed on a project with one such field, and the fields of its layer were told for no widget)."""
    try:
        found = layer.uniqueValues(index, profile.MAX_ZONE_FEATURES + 3)
    except (SystemError, TypeError):
        facts["blob"] = True
        return
    found = [_plain(value) for value in found]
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
    one reading of the attributes of its first ``EMPTIES_SAMPLE`` features without their shapes; nothing once the time
    is up, rather than a part. Whether it was read."""
    names = layer.fields()
    places = [names.lookupField(field["name"]) for field in facts["fields"]]
    request = QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry).setSubsetOfAttributes(
        [place for place in places if place >= 0]).setLimit(EMPTIES_SAMPLE)
    empties, read = [0] * len(places), 0
    for feature in layer.getFeatures(request):
        if read % _CLOCK_EVERY == 0 and clock() > deadline:
            return False
        read += 1
        attributes = feature.attributes()
        for rank, place in enumerate(places):
            if place >= 0 and _empty(_plain(attributes[place])):
                empties[rank] += 1
    for field, empty, place in zip(facts["fields"], empties, places):
        if read and place >= 0:
            field["null_share"] = empty / read
    return True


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


# The fields of the layers read for the agent (``_read_layer``): {layer id: (what the layer was, its profile, when it
# was read)}. One
# describe_layer and the create_widget calls after it read a layer once; a filter, features or fields that changed
# read it again, and so does a layer that is edited or whose data changed (``_watch``), and a reading older than
# ``READ_MAX_AGE``.
_READ = {}
_WATCHED = set()  # the ids of the layers whose changes forget their reading
# The file that holds the values of a layer, where it is not the one it is opened by: Shapefile, MapInfo
_VALUES_BESIDE = {".shp": ".dbf", ".tab": ".dat", ".mif": ".mid"}


def forget():
    """Another project is open: its layers may bear the ids of those of the last one (a .qgz keeps them), and they
    are other layers, which nothing watches yet (review of 26/12/2026: the values of the last one were told)."""
    _READ.clear()
    _WATCHED.clear()


def _gone(layer_id):
    _READ.pop(layer_id, None)
    _WATCHED.discard(layer_id)


def _state(layer):
    """What a reading of ``layer`` holds for: its filter, its features and its fields by name and type (review of
    26/12/2026: by their count alone, a field renamed was told under its old name, which create_widget refuses), and its
    file as it was written last (29/12/2026)."""
    return (layer.id(), layer.subsetString(), layer.featureCount(),
            tuple((field.name(), field.type()) for field in layer.fields()), _written(layer))


def _written(layer):
    """When the local file that holds the values of ``layer`` was written, and its size (``feature_count._file_times``):
    another program, or a script, can change values without QGIS knowing. None for a server, a web service, a memory
    layer or an archive, which only the age of the reading bounds."""
    from ..qgis.feature_count import _file_times
    provider = getattr(layer, "providerType", str)()  # "" for a stand-in
    path = (layer.source().split("|")[0] if provider == "ogr"
            else QgsDataSourceUri(layer.source()).database() if provider == "spatialite" else "")
    stem, suffix = os.path.splitext(path)
    beside = _VALUES_BESIDE.get(suffix.lower())
    if beside:
        return _file_times(stem + beside) or _file_times(stem + beside.upper())
    return _file_times(path) if path else None


def _edited(layer):
    try:
        return bool(layer.isEditable())
    except AttributeError:  # a stand-in
        return False


def _watch(layer):
    """Forget the reading of ``layer`` when its data changes or an edit ends: values change with the same count of
    features and the same fields."""
    layer_id = layer.id()
    if layer_id in _WATCHED:
        return
    try:
        for signal in (layer.dataChanged, layer.editingStopped):
            signal.connect(lambda *_args, layer_id=layer_id: _READ.pop(layer_id, None))
        # removed, then added again under its id: the new one is watched in its turn
        removed = getattr(layer, "willBeDeleted", None)
        if removed is not None:
            removed.connect(lambda *_args, layer_id=layer_id: _gone(layer_id))
        _WATCHED.add(layer_id)
    except (AttributeError, TypeError, RuntimeError):  # a stand-in, a layer deleted meanwhile: read again next time
        pass


def _read_layer(layer, project=None, budget=FLAW_BUDGET, clock=time.monotonic):
    """(the ``profile.LayerProfile`` of a valid vector layer, whether its values were all read), its fields read as
    ``read_project`` reads them within ``budget`` seconds; (None, False) for another layer. A web service, or a layer
    of more than ``FLAW_FEATURES`` features, is not read: its fields are technical by their names only (fid,
    osm_id). Kept until the layer changes, when it was read whole and is not being edited."""
    if not isinstance(layer, QgsVectorLayer) or not layer.isValid():
        return None, False
    state, edited = _state(layer), _edited(layer)
    kept = _READ.pop(state[0], None) if edited else _READ.get(state[0])
    if kept is not None and not edited and kept[0] == state and 0 <= clock() - kept[2] <= READ_MAX_AGE:
        return kept[1], True
    project = QgsProject.instance() if project is None else project
    deadline = clock() + budget
    facts = _facts(layer, project, (), late=False)
    if facts["remote"] or not facts["feature_count"] or facts["feature_count"] > FLAW_FEATURES:
        unread = _profiled(facts)
        return dataclasses.replace(unread, fields=tuple(dataclasses.replace(
            field, technical=field.name.casefold() in _TECHNICAL_NAMES) for field in unread.fields)), False
    names, whole = layer.fields(), True
    for field in facts["fields"]:
        if clock() > deadline:
            whole = False
            break
        _read_values(layer, names.lookupField(field["name"]), field)
    whole = _read_empties(layer, facts, deadline, clock) and whole
    read = _profiled(facts)
    if whole and not edited:
        _READ[state[0]] = (state, read, clock())
        _watch(layer)
    return read, whole


def _read_fields(layer, project=None, budget=FLAW_BUDGET, clock=time.monotonic):
    """The profile of ``_read_layer`` alone: None for what is no valid vector layer."""
    return _read_layer(layer, project, budget, clock)[0]


def layer_flaws(layer, project=None, budget=FLAW_BUDGET, clock=time.monotonic):
    """``{field: its flaw}`` (``profile.flaw``: technical, empty, constant, url) of the fields of a vector layer, read
    by ``_read_fields``: {} for another layer; a field not read in time has none."""
    read = _read_fields(layer, project, budget, clock)
    return {} if read is None else profile.flaws(read)


# What the agent is told of a field worth no widget (``field_refusal``, ``field_note``).
FLAWS_SAID = {profile.TECHNICAL: "is a technical field (an identifier, or keys and values for software)",
              profile.EMPTY: "is empty for most features (NULL, blank)",
              profile.CONSTANT: "has one value for every feature",
              profile.LINK: "holds web addresses: put it in the fields of a record, where it shows as a link"}
WORTH_A_FIELD = ("chart", "values", "range", "pick", "results", "record")  # the widgets a field worth nothing spoils
# The widgets that show the values of their field as names or bars, where a web address is a line nobody reads
NAMED_BY_THE_FIELD = ("chart", "pick", "results", "record")
# The kinds of field each widget takes, when not any read one: a range numbers, the others a name
_FITS = {"range": (profile.INTEGER, profile.REAL), "pick": (profile.TEXT,), "results": (profile.TEXT,),
         "record": (profile.TEXT,)}


def _flaw_of(layer, kind, field, project, read=None):
    """The flaw of ``field`` for a ``kind`` widget (one of ``WORTH_A_FIELD``) and the fields read worth one; ("", [])
    when it cannot be told: whatever fails then refuses nothing."""
    if kind not in WORTH_A_FIELD or not field:
        return "", []
    try:
        read = _read_fields(layer, project) if read is None else read
        if read is None:
            return "", []
        flaws = profile.flaws(read)
        fits = _FITS.get(kind)
        worth = [item.name for item in read.fields if item.distinct is not None and item.name not in flaws
                 and item.kind != profile.OTHER and (fits is None or item.kind in fits)]
        return flaws.get(field, ""), worth
    except Exception:  # a field not told is taken as the agent asks it
        logger.warning("The fields of a layer could not be told for a widget", exc_info=True)
        return "", []


def field_refusal(layer, kind, field, project=None):
    """Why ``field`` of ``layer`` makes no ``kind`` widget the agent asks for: a technical field, or web addresses as
    names or bars; the words of ``FLAWS_SAID`` and the fields read worth one. "" when it makes one: empty or of one
    value, it is made as asked and ``field_note`` says so. A widget made by the user takes the field they chose."""
    found, worth = _flaw_of(layer, kind, field, project)
    if not (found == profile.TECHNICAL or found == profile.LINK and kind in NAMED_BY_THE_FIELD):
        return ""
    return (f"{field!r} of {layer.name()!r} {FLAWS_SAID[found]}: no {kind} on it."
            + (f" Fields worth one: {', '.join(worth[:6])}." if worth else ""))


def field_note(layer, kind, field, project=None, read=None):
    """One line on ``field`` of the ``kind`` widget the agent made, empty for most features or of one value; "" for a
    field worth it."""
    found, _worth = _flaw_of(layer, kind, field, project, read)
    if found not in (profile.EMPTY, profile.CONSTANT):
        return ""
    return f"{field!r} of {layer.name()!r} {FLAWS_SAID[found]}: the {kind} is made as asked; tell the user."


def widget_reading(row, project=None):
    """The profile of the layer of ``row``, a widget the agent made, for ``widget_note`` and ``widget_fit``: read once for
    the two (a layer being edited, or one the time ran out on, is not kept). Of a figure, the names and the kinds of its
    fields are enough: nothing is read. None when it cannot be told: no failure of the widget."""
    try:
        from .store import layer_of
        layer = layer_of(row, project)
        if fitting.reads_field(row) and not fitting.reads_values(row):
            return profile.LayerProfile(layer.id(), layer.name(), fields=tuple(
                profile.FieldProfile(field.name(), _kind(field)) for field in layer.fields()))
        return _read_fields(layer, project) if row.get("field") and row.get("kind") in WORTH_A_FIELD else None
    except Exception:  # a word for the model, never a failure of the widget
        logger.warning("The layer of a widget made could not be read", exc_info=True)
        return None


def widget_note(row, project=None, read=None):
    """``field_note`` of the widget ``row`` the agent made, its layer found as the panels find it; "" when it cannot be
    told: a note not told is no failure of the widget. ``read``: its layer as ``widget_reading`` read it."""
    try:
        from .store import layer_of
        layer = layer_of(row, project)
    except Exception:
        logger.debug("The layer of a widget made could not be found", exc_info=True)
        return ""
    return field_note(layer, row.get("kind", ""), row.get("field") or "", project, read)


def widget_fit(row, read, beside=(), made=True):
    """Whether the widget ``row`` the agent made suits its field (``core/modules/widget_fit.misfit``), its layer as
    ``widget_reading`` read it, among the widgets ``beside`` it in its panel; "" when it does, or cannot be told.
    ``made``: False for a widget that was there (``widget_misfits``)."""
    try:
        return fitting.misfit(row, read, beside, made)
    except Exception:  # a word for the model, never a failure of the widget
        logger.warning("Whether a widget suits its field could not be told", exc_info=True)
        return ""


def widget_misfits(rows, project=None, budget=BUDGET, clock=time.monotonic):
    """``{id: what widget_fit says}`` of the widgets of a panel that is there, for describe_module: the layers are read
    on the main thread, once each, so the widgets left when ``budget`` seconds are spent are told nothing."""
    found, readings, start = {}, {}, clock()
    for row in rows:
        if not fitting.reads_field(row):
            continue
        if clock() - start >= budget:
            break
        reading = (row.get("layer_id"), fitting.reads_values(row))  # of a figure, only the names of the fields are read
        if reading not in readings:
            readings[reading] = widget_reading(row, project)
        said = widget_fit(row, readings[reading], rows, made=False)
        if said:
            found[row["id"]] = said
    return found


def propose_panels(project=None, limit=profile.DEFAULT_PROPOSALS, current_layer_id="", budget=BUDGET):
    """Panels for the project, as ``profile.propose`` offers them, beside the panels it already has."""
    project = QgsProject.instance() if project is None else project
    return profile.propose(read_project(project, budget), read_modules(project), limit, current_layer_id)
