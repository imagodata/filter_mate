# -*- coding: utf-8 -*-
"""What a filter can be built from: fields, values, a trial run, the state of the map.

Read-only, for the agent and for automation. Everything runs on the main thread of
QGIS, and answers plain dicts. A web service is never read to answer.
"""
from __future__ import annotations

import logging
import math
from typing import Any, Dict, List, Optional, Set, Tuple

from ...core.agent.sql_guard import expression_problem, filter_problem, quoted_identifiers
try:
    from ...filtermate_core.domain.layer_kind import LayerKind
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.layer_kind import LayerKind
from ..qgis.feature_count import exact_feature_count, features_to_read, note_trial
from ..qgis.result_notes import result_note
from .operations import _RUNNING, layer_kind, resolve_layer, running

logger = logging.getLogger('FilterMate.Introspection')

MAX_FIELDS = 500
# The fields a reading of the values of a layer looks at, its first ones (``project_profile``): the rest are listed
MAX_READ_FIELDS = 40
MAX_UNLISTED_CHARS = 1000  # of the names and types of the fields past MAX_FIELDS
# QgsFields.FieldOrigin (Qgis.FieldOrigin from 3.38), by its number, the same from 3.22 to 4: a join, an expression
_ORIGINS = {2: 'joined', 4: 'virtual'}
MAX_CLASSES = 100
MAX_VALUE_CHARS = 200
MAX_STYLE_FIELDS = 8  # the fields a style is drawn by, when it names no single one
MAX_VALUES = 200
MAX_SELECTIONS = 50
MAX_STAT_FEATURES = 500_000  # one pass on the main thread: beyond, QGIS would freeze for too long
MAX_GROUPS = 100
MAX_GROUPS_READ = 10_000
MAX_DISTINCT = 10_000
MAX_SAMPLE = 20
MAX_SAMPLE_FIELDS = 50
MAX_IDENTIFY_LAYERS = 20
MAX_IDENTIFY_BANDS = 20
IDENTIFY_PIXELS = 5
MAX_COORDINATE = 1e9
MAX_JOINS = 20
MAX_RELATIONS = 20
MAX_GROUP_CHARS = 200
# SQLite reads an unknown "name" as the text 'name': no error, and a filter that keeps the wrong features.
_UNKNOWN_NAME_IS_TEXT = ('ogr', 'spatialite')
_IMPLICIT_COLUMNS = frozenset({'fid', 'ogc_fid', 'rowid', 'geom', 'geometry', 'the_geom', 'wkb_geometry'})
# Their source says nothing of their features.
_NOT_REOPENABLE = ('memory',)


def _safe(getter, default=None):
    try:
        return getter()
    except (AttributeError, RuntimeError, TypeError, ValueError):
        return default


def _json_value(value: Any) -> Any:
    """A QGIS attribute as JSON: NULL is None, dates are ISO, long text is cut."""
    if value is None:
        return None
    is_null = getattr(value, 'isNull', None)
    if callable(is_null) and is_null():
        return None
    if isinstance(value, bool) or isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        return value[:MAX_VALUE_CHARS]
    to_string = getattr(value, 'toString', None)
    if callable(to_string):
        from qgis.PyQt.QtCore import Qt
        try:
            return to_string(Qt.DateFormat.ISODate)[:MAX_VALUE_CHARS]
        except TypeError:  # not a date (QByteArray...)
            pass
    return str(value)[:MAX_VALUE_CHARS]


def _refuse_web_service(layer) -> None:
    from ..qgis.source_capability_probe import capability_for_layer
    capability = capability_for_layer(layer)
    if capability is not None and capability.is_remote_service:
        # 2026-11-24: the way out said with the refusal; without it a model tried four tools, exported the layer
        # and could not open its own file again (a session of QGIS 4 on 'Pays du monde'). Only for a layer of a
        # vector service local_copy copies (a WMS copy is a rendered image, a WCS or a tile service is not copied).
        from ..qgis.stream_copy import can_copy, copy_limits
        way_out = (". local_copy makes a local copy of it over its area (area: a layer, a box or a WKT; up to "
                   f"{copy_limits().chat_max_features:,} features) that this tool reads")\
            if can_copy(layer) and layer_kind(layer) is LayerKind.VECTOR else ""
        raise ValueError(f"'{layer.name()}' is a web service: it is not read to answer this{way_out}")


def _copyable_service(layer) -> bool:
    """A vector layer of a web service that can be read in an area: WFS, OGC API Features, ArcGIS Feature Service."""
    if layer_kind(layer) is not LayerKind.VECTOR or not _is_web_service(layer):
        return False
    from ..qgis import service_area
    from ..qgis.stream_copy import can_copy
    return can_copy(layer) and service_area.supported(layer)  # QGIS before 3.26 cannot read a service within bounds


def _service_zone(layer):
    """``(rect, words)``: where a tool answers for a web service layer: the area it is cut to, else the work area
    (``work_area.resolve``); the rectangle is in the CRS of the layer.

    Raises:
        ValueError: No area to take, or one the layer cannot be asked in.
    """
    from qgis.core import QgsRectangle
    try:
        from ...filtermate_core.domain.source_capability import split_extent_subset
    except ImportError:  # loaded outside the plugin package (unit tests)
        from filtermate_core.domain.source_capability import split_extent_subset
    from .work_area import resolve
    _rest, clip, _clean = split_extent_subset(layer.subsetString())
    if clip is not None:
        return QgsRectangle(*clip), "the area this layer is cut to"
    found = resolve()
    return found.rect_in(layer.crs()), found.words


def _too_many(layer, words: str, cap: int) -> str:
    from ..qgis.stream_copy import copy_limits
    return (f"'{layer.name()}' holds more than {cap:,} features in {words}: a tool reads at most that many from a "
            f"service. Narrow it: local_copy with a smaller area (area), or filter the layer first (apply_filter, "
            f"its server applies it), then ask again; local_copy of the agent copies up to {copy_limits().chat_max_features:,}.")


def _service_read(layer, expression: str = '', cap: Optional[int] = None, seconds: Optional[float] = None,
                  own_filter: bool = True):
    """``(AreaRead, words, cap)``: the features of a web service layer in its area, at most ``cap``.

    2026-11-29 (audit P2): ``field_values``, ``preview_filter``, ``layer_statistics`` and ``sample_features`` refused a
    layer of a service ("local_copy makes a copy"): impossible to check a value or count before copying. They answer
    in the area, read bounded in a worker (``service_area.read``), and say when the area holds more than they read.

    The read waits in an event loop: it holds the busy guard meanwhile (``operations.running``), so that a call queued
    then (a ``remove_layers``) is refused instead of running nested and removing the layer under it.

    Raises:
        ValueError: A layer with virtual or joined fields, FilterMate busy with another operation, a service this QGIS
            cannot read within bounds, one that did not answer, no area to take.
    """
    from ..qgis import service_area
    from ..qgis.remote_materializer import materialization_limits
    from ...config.config import ENV_VARS
    # The service is read through a copy that has the fields of its server only (remote_materializer._bbox_source
    # refuses any other schema, which read as "the service did not answer").
    added = [name for name in layer.fields().names() if name.lower() not in _provider_field_names(layer)]
    if added:
        raise ValueError(f"'{layer.name()}' is a web service with virtual or joined fields ({', '.join(added[:10])}): "
                         "its server knows none of them, and it is read only with the fields of its server")
    if _RUNNING:  # called from the event loop another operation waits in
        raise ValueError(f"FilterMate is already running {_RUNNING[0]}: try again when it ends")
    limits = materialization_limits({'CONFIG_DATA': ENV_VARS.get('CONFIG_DATA', {})})  # APP.OPTIONS.REMOTE_MATERIALIZATION
    cap = int(cap or limits.max_features)
    rect, words = _service_zone(layer)
    with running('a service read'):
        found = service_area.read(layer, rect, cap, float(seconds or limits.timeout_seconds), expression=expression,
                                  own_filter=own_filter)
        if found.reason == 'unverified_filter':
            # Nothing came, and a read cannot tell no feature from an answer it could not check: the server counts.
            counted = service_area.count(layer, rect, filtered=own_filter)
            if counted.count != 0:
                raise ValueError(f"the service gave no feature in {words}, and could not confirm that it holds none: "
                                 "ask a smaller area, or check the layer on the map")
            found = service_area.AreaRead([], True, '', 0)
    return found, words, cap


def _resolve(reference: str):
    """Layer for an id or a name; among layers of the same name a vector one, as ``apply_filter`` picks.

    Raises:
        ValueError: The layer is broken. Reading a broken point cloud crashes QGIS.
    """
    layer = resolve_layer(reference)
    if layer is None:
        return None
    if layer.id() != reference:
        from qgis.core import QgsProject
        vectors = [item for item in QgsProject.instance().mapLayersByName(reference)
                   if layer_kind(item) is LayerKind.VECTOR]
        layer = vectors[0] if vectors else layer
    if not layer.isValid():
        raise ValueError(f"'{layer.name()}' is not available: its data source could not be opened")
    return layer


def _vector_layer(reference: str):
    """Project vector layer for ``reference``; None when absent, ValueError when of another kind."""
    layer = _resolve(reference)
    if layer is None:
        return None
    if layer_kind(layer) is not LayerKind.VECTOR:
        raise ValueError(f"'{layer.name()}' is not a vector layer")
    return layer


def work_area_cut(reference: str) -> str:
    """The cut by extent of the work area a web service layer was added over (a filter its server applies), '' when it has
    none now: ``apply_filter`` keeps it when a filter that replaced it is replaced in turn."""
    from ..qgis.work_area_cut import kept_cut
    layer = resolve_layer(reference)
    return kept_cut(layer) if layer is not None else ""


def describe_layer(reference: str) -> Optional[Dict[str, Any]]:
    """Fields, bands or attributes of a layer of any kind; None when it does not resolve."""
    layer = _resolve(reference)
    if layer is None:
        return None
    kind = layer_kind(layer)
    crs = _safe(layer.crs)
    _, group, visible = tree_places().get(layer.id(), (0, '', True))
    details: Dict[str, Any] = {
        'layer_id': layer.id(), 'name': layer.name(), 'layer_kind': kind.value,
        'provider_type': _safe(layer.providerType, '') or '',
        'crs_authid': (_safe(crs.authid, '') if crs is not None else '') or '',
        'visible': visible, 'group': group, 'extent': _layer_extent(layer), 'style': _style(layer, kind),
    }
    if kind is LayerKind.VECTOR:
        from .feature_edits import edit_state
        details.update(_vector_details(layer))
        details.update({'joins': _joins(layer), 'relations': _relations(layer), **edit_state(layer)})
    elif kind is LayerKind.RASTER:
        from ..qgis.stream_copy import is_rendered_map_copy
        details.update(_raster_details(layer))
        if is_rendered_map_copy(layer):
            details['rendered_map_copy'] = True
    elif kind is LayerKind.POINT_CLOUD:
        details.update(_point_cloud_details(layer))
    from ..agent.source_metadata import sources_of
    if sources := sources_of(layer):
        details['source_records'] = sources[:4]
    return details


def tree_places() -> Dict[str, Any]:
    """``{layer id: (rank, groups, visible)}`` of the layer tree, top first.

    ``groups`` are the groups above the layer, outermost first, joined by " / "; ``visible`` is the layer checked
    with every group above it.
    """
    from qgis.core import QgsProject
    root = QgsProject.instance().layerTreeRoot()
    places: Dict[str, Any] = {}
    for rank, node in enumerate(_safe(root.findLayers, []) or []):
        names: List[str] = []
        parent = _safe(node.parent)
        while parent is not None and parent is not root and _safe(parent.parent) is not None:
            names.append(_safe(parent.name, '') or '')
            parent = _safe(parent.parent)
        places[node.layerId()] = (rank, ' / '.join(reversed(names))[:MAX_GROUP_CHARS],
                                  bool(_safe(node.isVisible, True)))
    return places


def _rectangle(rectangle) -> List[float]:
    """``[xmin, ymin, xmax, ymax]``; empty for a rectangle that is null or not finite.

    A rectangle without width or height is kept: it is the extent of a single point, or of points in a row.
    """
    if rectangle is None or _safe(rectangle.isNull, True):
        return []
    numbers = [rectangle.xMinimum(), rectangle.yMinimum(), rectangle.xMaximum(), rectangle.yMaximum()]
    return numbers if all(math.isfinite(item) for item in numbers) else []


def _is_web_service(layer) -> bool:
    from ..qgis.source_capability_probe import capability_for_layer
    capability = _safe(lambda: capability_for_layer(layer))
    return capability is not None and bool(capability.is_remote_service)


def _layer_extent(layer) -> List[float]:
    """Extent in the layer CRS; a web service is not asked, it could read its features to answer."""
    return [] if _is_web_service(layer) else _rectangle(_safe(layer.extent))


def _style(layer, kind: LayerKind) -> Dict[str, Any]:
    """How the layer is drawn, without any attribute value: renderer, its field, how many classes, its colors, labels,
    scales."""
    style: Dict[str, Any] = {}
    renderer = _safe(layer.renderer)
    renderer_type = _safe(renderer.type) if renderer is not None else None
    if renderer_type:
        style['renderer'] = str(renderer_type)
    if kind is LayerKind.VECTOR and renderer is not None:
        attribute = _safe(renderer.classAttribute) if hasattr(renderer, 'classAttribute') else None
        if attribute:
            style['field'] = str(attribute)[:MAX_VALUE_CHARS]
        if not attribute or str(attribute) not in (_safe(lambda: layer.fields().names(), []) or []):
            if used := _style_fields(layer, renderer, attribute):  # rules, or an expression: no single field to name
                style['fields'] = used
        for classes in ('categories', 'ranges'):
            if hasattr(renderer, classes):
                style['classes'] = len(_safe(getattr(renderer, classes), []) or [])
        if _safe(layer.labelsEnabled, False):
            labeling = _safe(layer.labeling)
            settings = _safe(labeling.settings) if labeling is not None and _safe(labeling.type) == 'simple' else None
            style['labels'] = (str(_safe(lambda: settings.fieldName, '') or '')[:MAX_VALUE_CHARS]
                               if settings is not None else 'rules')
    from .map_coherence import layer_colors
    colors = layer_colors(layer)  # #rrggbb: the symbols of a vector layer, the ramp of a raster in pseudocolor
    if colors:
        style['colors'] = colors
    opacity = _safe(layer.opacity)
    if isinstance(opacity, (int, float)) and opacity < 1:
        style['opacity'] = round(float(opacity), 2)
    if _safe(layer.hasScaleBasedVisibility, False):
        # QGIS names them the other way round: minimumScale is the most zoomed out the layer still shows at.
        style.update({'min_scale': _safe(layer.minimumScale), 'max_scale': _safe(layer.maximumScale)})
    return style


def _style_fields(layer, renderer, attribute=None) -> List[str]:
    """The fields the classes of a style are drawn by, where its renderer names no field of its own: those the filters
    of its rules read, the most read first (rules by status within rules by type read the status more often: it is
    what the colours follow, and what a chart starts with), or those of the expression its categories or ranges
    classify on (``attribute``). ``MAX_STYLE_FIELDS`` at most, named as the layer writes them; names only, never a
    value. Nothing for a style that draws no class (a single symbol, whatever sizes or turns it), or that reads every
    attribute (asked on 21/12/2026: a chart of another field is grey where the map says nothing)."""
    from qgis.core import QgsExpression, QgsFeatureRequest
    if attribute:
        texts = [str(attribute)]
    else:
        root = _safe(renderer.rootRule) if hasattr(renderer, 'rootRule') else None
        rules = (_safe(root.descendants, []) or []) if root is not None else []
        texts = [text for text in (_safe(rule.filterExpression, '') for rule in rules) if text]
    every = getattr(QgsFeatureRequest, 'ALL_ATTRIBUTES', '#!allattributes!#')
    names = {str(name).casefold(): str(name) for name in _safe(lambda: layer.fields().names(), []) or []}
    read: Dict[str, int] = {}
    for text in texts:
        columns = _safe(lambda text=text: set(QgsExpression(text).referencedColumns()), None) or set()
        if every in columns:
            return []
        for name in {names[str(column).casefold()] for column in columns if str(column).casefold() in names}:
            read[name] = read.get(name, 0) + 1
    return [name[:MAX_VALUE_CHARS] for name in sorted(read, key=lambda name: (-read[name], name))[:MAX_STYLE_FIELDS]]


def _joins(layer) -> List[Dict[str, Any]]:
    from qgis.core import QgsProject
    joins: List[Dict[str, Any]] = []
    for join in (_safe(layer.vectorJoins, []) or [])[:MAX_JOINS]:
        other = QgsProject.instance().mapLayer(_safe(join.joinLayerId, '') or '')
        joins.append({'layer': other.name() if other is not None else '',
                      'field': _safe(join.joinFieldName, '') or '',
                      'target_field': _safe(join.targetFieldName, '') or '',
                      'prefix': _safe(join.prefix, '') or ''})
    return joins


def _relations(layer) -> List[Dict[str, Any]]:
    """The relations of the project this layer takes part in, as the child (it holds the key) or the parent; then its
    other links, with the ``origin`` that says each (``adapters/modules/links.py`` ``told``): a foreign key of its
    ``database``, the ``form`` of a field, a ``join``. ``followed``: whether the panels follow it by themselves; one a
    form or a join says is only offered to the user. The ``role`` of a layer in a join is ``unknown``: the layer joined
    may have several rows for one feature."""
    from qgis.core import QgsProject
    project = QgsProject.instance()
    manager = _safe(project.relationManager)
    if manager is None:
        return []
    try:
        from ..modules import links
        told = links.around(layer, project)
    except Exception:  # nosec B110 - links not read leave the relations as they are
        told = None

    def row(role, other, pairs, **said):
        return {**said, 'role': role, 'layer': other.name() if other is not None else '',
                'fields': [{'field': child if role == 'child' else parent,
                            'other_field': parent if role == 'child' else child} for child, parent in pairs.items()]}

    def followed(other):
        return not _is_web_service(layer) and not _is_web_service(other)  # a widget takes no web service
    relations: List[Dict[str, Any]] = []
    for role, getter, other_layer in (('child', manager.referencingRelations, 'referencedLayer'),
                                      ('parent', manager.referencedRelations, 'referencingLayer')):
        for relation in _safe(lambda: getter(layer), []) or []:
            pairs = _safe(relation.fieldPairs, {}) or {}  # {field of the child: field of the parent}
            other = _safe(getattr(relation, other_layer))
            relations.append(row(role, other, pairs, name=_safe(relation.name, '') or ''))
            if told is not None and other is not None:
                # ``told`` has no relation of several fields, nor a polymorphic one: no panel follows them
                ends = [(other.id(), parent, layer.id(), child) if role == 'child' else (
                    layer.id(), parent, other.id(), child) for child, parent in pairs.items()]
                relations[-1]['followed'] = (len(ends) == 1 and told.get(ends[0]) == links.RELATION
                                             and followed(other))
    for link, origin in (told or {}).items():
        if origin != links.RELATION:
            role, other = ('child', link.parent) if link.child == layer.id() else ('parent', link.child)
            other = project.mapLayer(other)
            relations.append({**row(role, other, {link.child_field: link.parent_field}), 'origin': origin,
                              'followed': origin in links.FOLLOWED and followed(other)})
            if origin == links.JOIN:
                relations[-1]['role'] = 'unknown'
    return relations[:MAX_RELATIONS]


# OGR files whose filter is run by SQLite rather than by the OGR SQL engine.
_SQLITE_STORAGE = ('gpkg', 'sqlite', 'geopackage')


def sql_dialect(layer) -> str:
    """The language a subset string of this vector layer is read in, so a filter can be written for it."""
    provider = (_safe(layer.providerType, '') or '').lower()
    if provider == 'postgres':
        return 'postgresql'
    if provider == 'spatialite':
        return 'sqlite'
    if provider == 'ogr':
        storage = (_safe(lambda: layer.dataProvider().storageType(), '') or '').lower()
        return 'sqlite' if any(name in storage for name in _SQLITE_STORAGE) else 'ogr_sql'
    return 'qgis_expression'  # memory, delimited text, web services...: QGIS evaluates it


def _vector_details(layer) -> Dict[str, Any]:
    from qgis.core import QgsWkbTypes
    stored = _provider_field_names(layer)
    flaws, fits = _told(layer)
    columns = layer.fields()
    every = list(columns)
    fields = [{'name': item.name(), 'type': item.typeName(), 'alias': item.alias() or '',
               'filterable': item.name().lower() in stored,
               **({'origin': origin} if (origin := _origin(columns, index)) else {}),
               **({'avoid': flaws[item.name()]} if item.name() in flaws else {})}
              for index, item in enumerate(every[:MAX_FIELDS])]
    unread = _fields_unread(every)
    count = _safe(lambda: exact_feature_count(layer))  # featureCount() of a filtered GeoPackage can ignore the filter
    why = _safe(lambda: result_note(layer), '')  # its filter does not keep exactly what was asked (2026-12-28)
    return {'fields': fields, **({'fields_unread': unread} if unread else {}),
            **({'widget_fields': fits} if fits else {}),
            'feature_count': -1 if count is None else count, **({'approximate': why} if why else {}),
            'subset': _safe(layer.subsetString, '') or '', 'sql_dialect': sql_dialect(layer),
            'geometry_type': _safe(lambda: QgsWkbTypes.displayString(layer.wkbType()), '') or ''}


def _origin(columns, index) -> str:
    """``joined`` or ``virtual`` for a field the layer adds to those of its source; "" for another one."""
    origin = _safe(lambda: columns.fieldOrigin(index))
    return _ORIGINS.get(_safe(lambda: int(getattr(origin, 'value', origin))), '')


def _fields_unread(fields: List[Any]) -> str:
    """What the description leaves out of a layer of many fields, "" for none: the values of the fields past
    ``MAX_READ_FIELDS`` are not read (no ``avoid``, none in ``widget_fields``), and those past ``MAX_FIELDS`` are not
    listed: they are counted, and named with their type as far as ``MAX_UNLISTED_CHARS`` go."""
    listed = fields[:MAX_FIELDS]
    if len(listed) <= MAX_READ_FIELDS:
        return ''
    said = (f"the last {len(listed) - MAX_READ_FIELDS} of fields, from {listed[MAX_READ_FIELDS].name()!r} on, had no "
            "value read: no avoid nor widget_fields tells of them; field_values reads one")
    if len(fields) > len(listed):
        names, size = [], 0
        for item in fields[MAX_FIELDS:]:
            name = f"{item.name()[:MAX_VALUE_CHARS]} ({item.typeName()})"
            size += len(name) + 2
            if size > MAX_UNLISTED_CHARS:
                names.append('…')
                break
            names.append(name)
        said += f". {len(fields) - len(listed)} more are not listed: {', '.join(names)}"
    return said


def _told(layer) -> Tuple[Dict[str, str], Dict[str, Any]]:
    """What one reading of ``layer`` tells of its fields (``ready_duos.layer_told``): those worth no widget
    (``profile.flaw``: technical, empty, constant, url), as the duos of « + » leave them out, for the model to leave
    them out too (2026-12-18); and those worth one, by what they hold, as the dashboards of « + » choose them, for the
    model to choose them so (26/12/2026). ({}, {}) when they cannot be told: the layer is described as before."""
    try:
        from ..modules.ready_duos import layer_told
        return layer_told(layer)
    except Exception:  # nosec B110 - a field not told is described as before
        return {}, {}


def _provider_field_names(layer) -> Set[str]:
    """Lower-case names the data source knows: not the virtual and joined fields, which its SQL cannot test."""
    provider = _safe(layer.dataProvider)
    return {item.name().lower() for item in provider.fields()} if provider is not None else set()


def _raster_details(layer) -> Dict[str, Any]:
    palette: List[Dict[str, Any]] = []
    palette_band = None
    renderer = _safe(layer.renderer)
    if renderer is not None and _safe(renderer.type) == 'paletted':
        palette_band = _safe(renderer.band)
        for item in (_safe(renderer.classes, []) or [])[:MAX_CLASSES]:
            value = item.value
            palette.append({'value': int(value) if float(value).is_integer() else value, 'label': item.label})
    bands = []
    for number in range(1, (_safe(layer.bandCount, 0) or 0) + 1):
        band: Dict[str, Any] = {'band': number, 'name': _safe(lambda n=number: layer.bandName(n), '') or ''}
        if number == palette_band:
            band['classes'] = palette
        bands.append(band)
    return {'bands': bands, 'geometry_type': 'Raster', 'pixel_size': _safe(layer.rasterUnitsPerPixelX)}


def _point_cloud_details(layer) -> Dict[str, Any]:
    collection = _safe(layer.attributes)
    names = [item.name() for item in (_safe(collection.attributes, []) if collection is not None else [])]
    count = _safe(layer.pointCount, -1)
    return {'attributes': names, 'feature_count': count if isinstance(count, int) else -1,
            'geometry_type': 'PointCloud', 'subset': _safe(layer.subsetString, '') or ''}


def field_values(reference: str, field_name: str, search: str = '', limit: int = 50) -> Optional[Dict[str, Any]]:
    """Distinct values of a field; None when the layer or the field does not resolve.

    Raises:
        ValueError: Not a vector layer, or a web service.
    """
    layer = _vector_layer(reference)
    if layer is None:
        return None
    index = layer.fields().lookupField(field_name)
    if index < 0:
        return None
    limit = max(1, min(int(limit), MAX_VALUES))
    field = layer.fields().at(index)
    zone: Dict[str, Any] = {}
    if _copyable_service(layer):
        read, words, cap = _service_read(layer)
        distinct, seen = [], set()
        wanted = (search or '').lower()
        for feature in read.features:
            value = feature.attribute(index)
            shown = _json_value(value)  # what the answer holds: a date as its ISO text, not as a QDate
            key = (type(shown).__name__, str(shown))
            if key in seen or (wanted and wanted not in str(shown).lower()):
                continue
            seen.add(key)
            distinct.append(value)
        found = distinct
        zone = {'area': words, 'features_read': len(read.features)}
        if not read.complete:
            zone['complete'] = False
            zone['note'] = (f"read from the first {cap:,} features of {words}, the area holds more: other values may "
                            "exist; narrow the area, or filter the layer, to be sure")
    else:
        _refuse_web_service(layer)
        # One more than asked tells whether there are others, and one more for the NULL left out below.
        found = (layer.uniqueStringsMatching(index, search, limit + 2) if search
                 else layer.uniqueValues(index, limit + 2))
    converted = [_json_value(item) for item in found]
    # A value cut to fit would give a filter that matches nothing.
    values = [value for value in converted
              if value is not None and not (isinstance(value, str) and len(value) >= MAX_VALUE_CHARS)]
    values.sort(key=lambda item: (isinstance(item, str), item))
    result: Dict[str, Any] = {'layer_name': layer.name(), 'field': field.name(),
                              'values': values[:limit], 'truncated': len(values) > limit}
    result.update(zone)
    if not search and (field.isNumeric() or field.isDateOrTime()):
        if zone:
            result['minimum'], result['maximum'] = (values[0], values[-1]) if values else (None, None)
        else:
            result['minimum'] = _json_value(_safe(lambda: layer.minimumValue(index)))
            result['maximum'] = _json_value(_safe(lambda: layer.maximumValue(index)))
    return result


def preview_filter(reference: str, expression: str) -> Optional[Dict[str, Any]]:
    """What ``expression`` would keep, on a private layer of the same source; None when it does not resolve.

    Raises:
        ValueError: Not a vector layer, a source that cannot be reopened, a web service,
            or an expression that is more than a plain filter (this is announced as read-only).
    """
    from qgis.core import QgsFeatureRequest, QgsVectorLayer
    from ...infrastructure.database.sql_utils import safe_set_subset_string

    problem = filter_problem(expression)
    if problem:
        raise ValueError(f"This expression cannot be tried: {problem}")
    layer = _vector_layer(reference)
    if layer is None:
        return None
    if layer.providerType() in _NOT_REOPENABLE:
        raise ValueError(f"'{layer.name()}' is held in memory and cannot be tried on a copy: apply the filter directly")
    answer: Dict[str, Any] = {'layer_name': layer.name(), 'expression': expression}
    if _copyable_service(layer):
        return _preview_in_area(layer, expression, answer)
    _refuse_web_service(layer)
    unknown = _unknown_names(layer, expression)
    if unknown:
        return {**answer, 'valid': False, 'error': (
            f"unknown field(s): {', '.join(unknown)}. Field names take double quotes, text values single quotes.")}
    options = QgsVectorLayer.LayerOptions(False, False)
    # Read-only where QGIS can (3.28): a GeoPackage opened to be written is switched to its write-ahead log and
    # back, which rewrites the header of the file. A trial announced as changing nothing changed the file of the
    # user, and the counts kept for the file as it was (feature_count) were lost each time.
    if hasattr(options, 'forceReadOnly'):
        options.forceReadOnly = True
    trial = QgsVectorLayer(layer.source(), 'filtermate_preview', layer.providerType(), options)
    if not trial.isValid():
        return {**answer, 'valid': False, 'error': 'the data source could not be opened to try this filter'}
    if not safe_set_subset_string(trial, expression):
        return {**answer, 'valid': False, 'error': _provider_error(trial) or 'the provider refused this expression'}
    count = trial.featureCount()
    # OGR accepts invalid SQL in setSubsetString: it only shows when reading, as no count and no feature.
    error = _provider_error(trial)
    if error or (count < 0 and not any(True for _ in trial.getFeatures(QgsFeatureRequest().setLimit(1)))):
        return {**answer, 'valid': False, 'error': error or 'the provider could not run this expression'}
    # featureCount() told whether it runs; of a filtered GeoPackage it can be the count of the whole table.
    exact = exact_feature_count(trial)
    if exact is not None:
        note_trial(trial, exact)  # the filter applied next is not counted again (feature_count.adopt_trial)
    return {**answer, 'valid': True, 'feature_count': -1 if exact is None else exact}


def _preview_in_area(layer, expression: str, answer: Dict[str, Any]) -> Dict[str, Any]:
    """What ``expression`` keeps of the features of a web service layer in its area: read there, bounded, and tested
    here (a QGIS expression on each feature); ``complete`` False when the area holds more than was read."""
    from qgis.core import QgsExpression
    parsed = QgsExpression(expression)
    if parsed.hasParserError():
        return {**answer, 'valid': False, 'error': parsed.parserErrorString()[:MAX_VALUE_CHARS]}
    known = {name.lower() for name in layer.fields().names()} | _IMPLICIT_COLUMNS
    unknown = sorted({name for name in quoted_identifiers(expression) if name.lower() not in known})
    if unknown:
        return {**answer, 'valid': False, 'error': (
            f"unknown field(s): {', '.join(unknown)}. Field names take double quotes, text values single quotes.")}
    read, words, cap = _service_read(layer, expression=expression, own_filter=False)  # a trial replaces the filter
    answer.update({'valid': True, 'feature_count': len(read.features), 'area': words})
    if not read.complete:
        answer['complete'] = False
        answer['note'] = (f"at least {len(read.features):,} of the first {cap:,} features of {words} are kept: the "
                          "area holds more. Narrow it (local_copy with a smaller area) or add a condition, to count "
                          "them all")
    return answer


def _unknown_names(layer, expression: str) -> List[str]:
    """Quoted names that are no field, on the providers where such a name silently becomes text."""
    if layer.providerType() not in _UNKNOWN_NAME_IS_TEXT:
        return []
    known = _provider_field_names(layer) | _IMPLICIT_COLUMNS
    return sorted({name for name in quoted_identifiers(expression) if name.lower() not in known})


def _provider_error(layer) -> str:
    provider = _safe(layer.dataProvider)
    if provider is None or not _safe(provider.hasErrors, False):
        return ''
    errors = _safe(provider.errors, []) or []
    if not errors:
        return ''
    from ...infrastructure.logging.redaction import mask_for_model
    return mask_for_model(str(errors[-1]))[:MAX_VALUE_CHARS]  # it quotes the source; masked before it is cut


def _crs_label(crs) -> str:
    """A CRS as its identifier, or its short description when it has none (a CRS defined in the project)."""
    return str(_safe(crs.authid, '') or _safe(crs.description, '') or '')


def map_context() -> Dict[str, Any]:
    """CRS, extent, scale, active layer and selections; ``available`` False without a canvas."""
    from qgis.core import QgsProject, QgsVectorLayer
    try:
        from qgis.utils import iface
    except ImportError:
        iface = None
    project = QgsProject.instance()
    from .measures import project_units
    context: Dict[str, Any] = {'project_crs': _crs_label(project.crs()),
                               'project_units': str(_safe(project_units, '') or '')}
    selections: List[Dict[str, Any]] = []
    for layer in project.mapLayers().values():
        if isinstance(layer, QgsVectorLayer):
            count = _safe(layer.selectedFeatureCount, 0) or 0
            if count:
                selections.append({'layer_id': layer.id(), 'name': layer.name(), 'selected_count': count})
    context['selections'] = selections[:MAX_SELECTIONS]
    from .layouts import layout_names
    context['layouts'] = _safe(layout_names, []) or []
    canvas = _safe(iface.mapCanvas) if iface is not None else None
    if canvas is None:
        return {**context, 'available': False}
    context.update({
        'available': True,
        'canvas_crs': _safe(lambda: _crs_label(canvas.mapSettings().destinationCrs()), '') or '',
        'extent_wkt': _safe(lambda: canvas.extent().asWktPolygon(), '') or '',
        'extent': _rectangle(_safe(canvas.extent)),
        'scale': _safe(canvas.scale),
    })
    active = _safe(iface.activeLayer)
    if active is not None:
        context.update({'active_layer_id': active.id(), 'active_layer_name': active.name()})
    return context


# --- reading the features: statistics, a sample, what lies at a point -------------------------------------------

def _checked_expression(layer, expression: str) -> str:
    """A QGIS expression written by a model, as ``select_features`` accepts it.

    Raises:
        ValueError: More than a plain condition, a syntax error, or a field the layer does not have.
    """
    from qgis.core import QgsExpression
    problem = expression_problem(expression)
    if problem:
        raise ValueError(f"this expression cannot be used: {problem}")
    check = QgsExpression(expression)
    if check.hasParserError():
        raise ValueError(f"invalid QGIS expression: {check.parserErrorString()}")
    known = {item.name().lower() for item in layer.fields()}
    unknown = sorted({name for name in quoted_identifiers(expression) if name.lower() not in known})
    if unknown:
        raise ValueError(f"unknown field(s): {', '.join(unknown)}")
    return expression


def _request(layer, attributes: List[int], geometry: bool, selected_only: bool, expression: str = ''):
    """A request for these attributes only, of the selected features or of those matching ``expression``."""
    from qgis.core import QgsFeatureRequest
    from .measures import measure_context
    request = QgsFeatureRequest()
    # The variables of the project and of the layer: without them a variable of the project reads empty (audit of
    # 2026-11-24); and $area, $length, $perimeter in metres, whatever the settings of the project (2026-11-29).
    request.setExpressionContext(measure_context(layer))
    if not geometry:
        request.setFlags(QgsFeatureRequest.Flag.NoGeometry)
    request.setSubsetOfAttributes(attributes)
    if selected_only and not layer.selectedFeatureCount():
        raise ValueError(f"no feature is selected on '{layer.name()}'")
    if expression:
        request.setFilterExpression(_checked_expression(layer, expression))
    elif selected_only:
        from ..qgis.selected_features import filter_selected
        filter_selected(request, layer)
    return request


def distance_area(layer):
    """``(QgsDistanceArea, planar, ellipsoid)`` for the geometries of ``layer``.

    On the ellipsoid of the project, or of the layer CRS when the project has none (2026-11-29: also for a projection,
    a measure planar in Web Mercator is 87 % too large at 43 degrees); planar, in the units of the CRS, only for a CRS
    without an ellipsoid.
    """
    from qgis.core import QgsDistanceArea, QgsProject
    from .measures import measure_ellipsoid
    project = QgsProject.instance()
    crs = layer.crs()
    ellipsoid = measure_ellipsoid(crs, project)
    calculator = QgsDistanceArea()
    calculator.setSourceCrs(crs, project.transformContext())
    planar = ellipsoid.upper() in ('', 'NONE')
    if not planar:
        calculator.setEllipsoid(ellipsoid)
    return calculator, planar, ellipsoid


def _measurer(layer, measure: str):
    """``(function of a geometry, unit, ellipsoid)`` measuring lengths in metres or areas in square metres.

    As :func:`distance_area`: on the ellipsoid of the project, or of the layer CRS when the project has none.
    """
    from qgis.core import QgsUnitTypes, QgsWkbTypes
    calculator, planar, ellipsoid = distance_area(layer)
    polygons = QgsWkbTypes.geometryType(layer.wkbType()) == QgsWkbTypes.GeometryType.PolygonGeometry
    lines = QgsWkbTypes.geometryType(layer.wkbType()) == QgsWkbTypes.GeometryType.LineGeometry
    if measure == 'area':
        if not polygons:
            raise ValueError(f"'{layer.name()}' has no polygons: it has no area to measure")
        target = QgsUnitTypes.AreaUnit.AreaSquareMeters

        def run(geometry):
            return calculator.convertAreaMeasurement(calculator.measureArea(geometry), target)
        unit = 'm2'
    else:
        if not (polygons or lines):
            raise ValueError(f"'{layer.name()}' has neither lines nor polygons: it has no length to measure")
        target = QgsUnitTypes.DistanceUnit.DistanceMeters
        length = calculator.measurePerimeter if polygons else calculator.measureLength

        def run(geometry):
            return calculator.convertLengthMeasurement(length(geometry), target)
        unit = 'm'
    if planar and _safe(layer.crs().isGeographic, False):
        unit = 'degrees' if measure == 'length' else 'square degrees'
    return run, unit, '' if planar else ellipsoid


class _Series:
    """Count, sum, extremes and spread of the values of one pass."""

    def __init__(self, numeric: bool) -> None:
        self.numeric = numeric
        self.count = 0
        self.nulls = 0
        self.total = 0.0
        self.squares = 0.0
        self.minimum: Any = None
        self.maximum: Any = None
        self.distinct: Set[Any] = set()

    def add(self, value: Any) -> None:
        if value is None or (isinstance(value, float) and not math.isfinite(value)):
            self.nulls += 1
            return
        self.count += 1
        if self.numeric and isinstance(value, (int, float)) and not isinstance(value, bool):
            self.total += value
            self.squares += value * value
        elif len(self.distinct) <= MAX_DISTINCT:
            self.distinct.add(value)
        try:
            self.minimum = value if self.minimum is None or value < self.minimum else self.minimum
            self.maximum = value if self.maximum is None or value > self.maximum else self.maximum
        except TypeError:  # values of several types in one field: no order
            pass

    def summary(self) -> Dict[str, Any]:
        answer: Dict[str, Any] = {'count': self.count, 'nulls': self.nulls, 'minimum': self.minimum,
                                  'maximum': self.maximum}
        if self.numeric:
            mean = self.total / self.count if self.count else None
            answer.update({'sum': _rounded(self.total), 'mean': _rounded(mean)})
            if self.count > 1:
                variance = max(self.squares / self.count - mean * mean, 0.0)
                answer['stdev'] = _rounded(math.sqrt(variance * self.count / (self.count - 1)))
        else:
            answer['distinct'] = min(len(self.distinct), MAX_DISTINCT)
            answer['distinct_truncated'] = len(self.distinct) > MAX_DISTINCT
        return answer


def _rounded(value: Any) -> Any:
    """Six significant digits: a sum of floats does not need its noise."""
    if not isinstance(value, float) or not math.isfinite(value) or value == 0:
        return value
    return round(value, max(0, 6 - int(math.floor(math.log10(abs(value)))) - 1)) if abs(value) < 1e6 else round(value, 1)


def layer_statistics(reference: str, field_name: str = '', group_by: str = '', measure: str = '',
                     selected_only: bool = False, limit: int = 20, *, extent=None) -> Optional[Dict[str, Any]]:
    """Statistics of a field or of the geometries of a vector layer, in all or by the values of another field.

    Counts the features when neither ``field_name`` nor ``measure`` is given. One pass over the features the layer
    shows now (its filter applies), over its selection, or inside a rectangle in the layer CRS.
    None when the layer or a field does not resolve.

    Raises:
        ValueError: Not a vector layer, a web service, more features than ``MAX_STAT_FEATURES``, too many groups,
            a measure the geometries do not have, or nothing selected with ``selected_only``.
    """
    layer = _vector_layer(reference)
    if layer is None:
        return None
    fields = layer.fields()
    index = fields.lookupField(field_name) if field_name else -1
    group_index = fields.lookupField(group_by) if group_by else -1
    if (field_name and index < 0) or (group_by and group_index < 0):
        return None
    if measure not in ('', 'length', 'area'):
        raise ValueError("measure is 'length', 'area' or nothing")
    if field_name and measure:
        raise ValueError('give a field or a measure, not both')
    if selected_only and extent is not None:
        raise ValueError('give a selection or an extent, not both')
    in_area = ''
    if _copyable_service(layer) and extent is None:
        # A web service: its features of the area, read bounded in a worker; statistics of a part would mislead, so an
        # area that holds more than the bound is refused, with what to do (2026-11-29, audit P2).
        if selected_only and layer.selectedFeatureCount():
            raise ValueError(f"'{layer.name()}' is a web service: its selection is not read; give selected_only false")
        found, in_area, cap = _service_read(layer)
        if not found.complete:
            raise ValueError(_too_many(layer, in_area, cap))
        known, rows = len(found.features), iter(found.features)
    else:
        _refuse_web_service(layer)
        if selected_only:
            known = layer.selectedFeatureCount()
        else:
            known = -1 if extent is not None else (_safe(lambda: features_to_read(layer), -1) or 0)
        rows = None
    too_many = (f"'{layer.name()}' has more than {MAX_STAT_FEATURES} features to read: filter it or select "
                "features first")
    if known > MAX_STAT_FEATURES:
        raise ValueError(too_many)
    run, unit, ellipsoid = _measurer(layer, measure) if measure else (None, '', '')
    numeric = bool(measure) or (index >= 0 and fields.at(index).isNumeric())
    if rows is None:
        request = _request(layer, [item for item in (index, group_index) if item >= 0], bool(measure), selected_only)
        if extent is not None:
            from qgis.core import QgsFeatureRequest
            request.setFilterRect(extent).setFlags(request.flags() | QgsFeatureRequest.Flag.ExactIntersect)
            request.setLimit(MAX_STAT_FEATURES + 1)
        rows = layer.getFeatures(request)
    overall = _Series(numeric)
    groups: Dict[Any, _Series] = {}
    read = 0
    for feature in rows:
        read += 1
        if read > MAX_STAT_FEATURES:
            raise ValueError(too_many)
        if measure:
            geometry = feature.geometry()
            value = None if geometry is None or geometry.isNull() else run(geometry)
        elif index >= 0:
            value = _json_value(feature.attribute(index))
        else:
            value = 1  # counting features
        overall.add(value)
        if group_index >= 0:
            key = _json_value(feature.attribute(group_index))
            series = groups.get(key)
            if series is None:
                if len(groups) >= MAX_GROUPS_READ:
                    raise ValueError(f"'{group_by}' takes more than {MAX_GROUPS_READ} values: group by another field")
                series = groups[key] = _Series(numeric)
            series.add(value)
    answer: Dict[str, Any] = {'layer_name': layer.name(), 'field': fields.at(index).name() if index >= 0 else '',
                              'measure': measure, 'unit': unit, 'ellipsoid': ellipsoid, 'selected_only': selected_only,
                              'feature_count': read}
    if in_area:
        answer['area'] = in_area
    counting = index < 0 and not measure
    if not counting:
        answer['statistics'] = overall.summary()
    if group_index >= 0:
        limit = max(1, min(int(limit), MAX_GROUPS))
        # The largest by what was asked: the sum of the numbers of a field or of a measure, else the features. Ranked by
        # the number of features, a question of "which commune has the largest built area" lost its answer past the
        # groups kept (audit 2026-11-18).
        by_sum = numeric and not counting
        ranked = sorted(groups.items(), key=lambda item: (-item[1].total if by_sum else 0,
                                                          -(item[1].count + item[1].nulls), str(item[0])))
        answer.update({
            'group_by': fields.at(group_index).name(), 'groups_total': len(ranked), 'truncated': len(ranked) > limit,
            'ranked_by': 'sum' if by_sum else 'feature_count',
            'groups': [{'value': key, 'feature_count': series.count + series.nulls,
                        **({} if counting else series.summary())} for key, series in ranked[:limit]]})
    return answer


def _shape(geometry) -> Optional[Dict[str, Any]]:
    """Where a geometry is, without its vertices: its type, its centroid and its bounding box."""
    from qgis.core import QgsWkbTypes
    if geometry is None or geometry.isNull():
        return None
    centroid = _safe(lambda: geometry.centroid().asPoint())
    return {'type': _safe(lambda: QgsWkbTypes.displayString(geometry.wkbType()), '') or '',
            'centroid': [centroid.x(), centroid.y()] if centroid is not None else [],
            'bbox': _rectangle(_safe(geometry.boundingBox))}


def _attributes(feature, indexes: List[int], fields) -> Dict[str, Any]:
    return {fields.at(index).name(): _json_value(feature.attribute(index)) for index in indexes}


def _shown_extent(layer):
    """The extent of the map in the CRS of a web service layer: what its server was already asked to draw it.

    A web service is never read as a whole: its server would send every feature, on the main thread and out of reach
    of Stop. What the map shows is a request it has answered, a few features of it one more of the same size.

    Raises:
        ValueError: No map here, or a map that cannot be expressed in the CRS of the layer.
    """
    from qgis.core import QgsCoordinateTransform, QgsCsException, QgsProject
    try:
        from qgis.utils import iface
        canvas = iface.mapCanvas() if iface is not None else None
    except ImportError:
        canvas = None
    if canvas is None:
        raise ValueError(f"'{layer.name()}' is a web service: it is read where the map shows it, and QGIS has no map here")
    # Only what the map really drew was asked of the server: a layer unchecked, or out of its scale range, was not.
    node = QgsProject.instance().layerTreeRoot().findLayer(layer.id())
    if node is None or not node.isVisible() or not layer.isInScaleRange(canvas.scale()):
        raise ValueError(f"'{layer.name()}' is a web service the map does not show now: check it in the layer tree "
                         "and zoom to where its features are, then ask again")
    try:
        extent = QgsCoordinateTransform(canvas.mapSettings().destinationCrs(), layer.crs(),
                                        QgsProject.instance()).transformBoundingBox(canvas.extent())
    except QgsCsException:
        raise ValueError(f"the map extent cannot be expressed in the CRS of '{layer.name()}'") from None
    if not extent.isFinite() or extent.isEmpty():
        raise ValueError(f"the map extent cannot be expressed in the CRS of '{layer.name()}'")
    return extent


def _field_indexes(layer, names: Optional[List[str]]) -> List[int]:
    """Indexes of ``names``, or of the first ``MAX_SAMPLE_FIELDS`` fields.

    Raises:
        ValueError: A name is no field of the layer.
    """
    fields = layer.fields()
    if not names:
        return list(range(min(fields.count(), MAX_SAMPLE_FIELDS)))
    indexes = [fields.lookupField(name) for name in names[:MAX_SAMPLE_FIELDS]]
    unknown = [name for name, index in zip(names, indexes) if index < 0]
    if unknown:
        raise ValueError(f"unknown field(s): {', '.join(unknown)}")
    return indexes


def sample_features(reference: str, limit: int = 5, fields: Optional[List[str]] = None, expression: str = '',
                    selected_only: bool = False, geometry: bool = False) -> Optional[Dict[str, Any]]:
    """A few features of a vector layer, with their attributes; None when the layer does not resolve.

    Raises:
        ValueError: Not a vector layer, a web service, an unknown field, an expression that is more than a plain
            condition, or nothing selected with ``selected_only``.
    """
    layer = _vector_layer(reference)
    if layer is None:
        return None
    limit = max(1, min(int(limit), MAX_SAMPLE))
    indexes = _field_indexes(layer, fields)
    shown_only = _is_web_service(layer)
    if _copyable_service(layer):
        # In the area of the layer, a few features of it (with a condition too): read bounded, in a worker.
        if selected_only:
            raise ValueError(f"'{layer.name()}' is a web service: nothing is selected in it to sample; give an "
                             "expression instead")
        if expression:
            problem = expression_problem(expression)
            if problem:
                raise ValueError(f"This expression cannot be used: {problem}")
        # With a condition, the features of the area are read up to the cap of the tools and the first ones that meet it
        # are kept; without, a few are enough.
        found, words, _cap = _service_read(layer, expression=expression, cap=None if expression else limit + 1,
                                           seconds=60.0 if expression else 30.0)
        rows = []
        for feature in found.features[:limit]:
            row = {'attributes': _attributes(feature, indexes, layer.fields())}  # no fid: the clone numbers its own
            if geometry:
                row['geometry'] = _shape(feature.geometry())
            rows.append(row)
        crs = _safe(layer.crs)
        return {'layer_name': layer.name(), 'crs_authid': (_safe(crs.authid, '') if crs is not None else '') or '',
                'features': rows, 'truncated': len(found.features) > limit or not found.complete,
                'fields_truncated': not fields and layer.fields().count() > MAX_SAMPLE_FIELDS, 'scope': words}
    if shown_only:
        if expression or selected_only:
            raise ValueError(f"'{layer.name()}' is a web service: only a few of the features the map shows are read, "
                             "without expression nor selection (filter the layer first, its server applies the filter)")
        request = _request(layer, indexes, geometry, False)
        request.setFilterRect(_shown_extent(layer))
    else:
        request = _request(layer, indexes, geometry, selected_only, expression)
    request.setLimit(limit + 1)  # one more tells whether there are others
    rows: List[Dict[str, Any]] = []
    for feature in layer.getFeatures(request):
        row: Dict[str, Any] = {'fid': feature.id(), 'attributes': _attributes(feature, indexes, layer.fields())}
        if geometry:
            row['geometry'] = _shape(feature.geometry())
        rows.append(row)
    crs = _safe(layer.crs)
    return {'layer_name': layer.name(), 'crs_authid': (_safe(crs.authid, '') if crs is not None else '') or '',
            'features': rows[:limit], 'truncated': len(rows) > limit,
            'fields_truncated': not fields and layer.fields().count() > MAX_SAMPLE_FIELDS,
            'scope': 'the features the map shows' if shown_only else 'the layer'}


def _distance_in(point_crs: Any, map_crs: Any, x: float, y: float, distance: float, project: Any) -> float:
    """``distance`` of the map around the point (x, y), in the units of ``point_crs``; 0.0 when it cannot be told."""
    from qgis.core import QgsCoordinateTransform, QgsPointXY
    try:
        here = QgsCoordinateTransform(point_crs, map_crs, project).transform(QgsPointXY(x, y))
        aside = QgsCoordinateTransform(map_crs, point_crs, project).transform(
            QgsPointXY(here.x() + distance, here.y()))
    except Exception:  # QgsCsException: a point outside what the CRS covers
        return 0.0
    found = math.hypot(aside.x() - x, aside.y() - y)
    return found if math.isfinite(found) else 0.0


def _identify_layers(references: Optional[List[str]]) -> List[Any]:
    """The layers named, or the visible vector and raster layers of the tree, top first."""
    from qgis.core import QgsProject
    if references:
        layers = []
        for reference in references[:MAX_IDENTIFY_LAYERS]:
            layer = _resolve(reference)
            if layer is None:
                raise ValueError(f"layer {reference!r} not found")
            layers.append(layer)
        return layers
    project = QgsProject.instance()
    places = tree_places()
    ranked = sorted((rank, layer_id) for layer_id, (rank, _, visible) in places.items() if visible)
    layers = [project.mapLayer(layer_id) for _, layer_id in ranked]
    return [layer for layer in layers if layer is not None and _safe(layer.isValid, False)
            and layer_kind(layer) in (LayerKind.VECTOR, LayerKind.RASTER)][:MAX_IDENTIFY_LAYERS]


def identify_at(x: float, y: float, crs: str = '', layers: Optional[List[str]] = None,
                tolerance: Optional[float] = None, limit: int = 5) -> Dict[str, Any]:
    """The features and the raster values at a point, as the Identify tool of QGIS reads them.

    ``crs`` is the CRS of the map by default, ``tolerance`` (in its units) five pixels of the map, or nothing
    without a map. Web services are left out and named in ``skipped``.

    Raises:
        ValueError: Coordinates out of range, an unknown CRS, a layer that does not resolve.
    """
    from qgis.core import (
        QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeatureRequest, QgsGeometry, QgsPointXY, QgsProject,
        QgsRectangle,
    )
    try:
        from qgis.utils import iface
    except ImportError:
        iface = None
    if not all(isinstance(item, (int, float)) and math.isfinite(item) and abs(item) < MAX_COORDINATE for item in (x, y)):
        raise ValueError('these coordinates are out of range')
    project = QgsProject.instance()
    canvas = _safe(iface.mapCanvas) if iface is not None else None
    map_crs = _safe(lambda: canvas.mapSettings().destinationCrs()) if canvas is not None else None
    point_crs = QgsCoordinateReferenceSystem(crs) if crs else (map_crs or project.crs())
    if crs and not point_crs.isValid():
        raise ValueError(f"unknown CRS {crs!r}")
    if tolerance is None:
        tolerance = 0.0
        if canvas is not None and map_crs is not None:
            tolerance = IDENTIFY_PIXELS * (_safe(canvas.mapUnitsPerPixel, 0.0) or 0.0)
            if map_crs != point_crs:
                # Five pixels of the map, in the units of the point: a point given in degrees on a map in metres
                # used to get no distance at all, and found neither points nor lines.
                tolerance = _distance_in(point_crs, map_crs, x, y, tolerance, project)
    tolerance = max(0.0, min(float(tolerance), MAX_COORDINATE))
    limit = max(1, min(int(limit), MAX_SAMPLE))
    area = QgsRectangle(x - tolerance, y - tolerance, x + tolerance, y + tolerance)
    found: List[Dict[str, Any]] = []
    skipped: List[str] = []
    for layer in _identify_layers(layers):
        if _is_web_service(layer):
            skipped.append(layer.name())
            continue
        kind = layer_kind(layer)
        try:
            transform = QgsCoordinateTransform(point_crs, layer.crs(), project)
            if kind is LayerKind.VECTOR:
                box = transform.transformBoundingBox(area)
                if not tolerance:  # a rectangle without size can be read as no rectangle at all
                    box.grow(max(abs(box.xMinimum()), abs(box.yMinimum()), 1.0) * 1e-9)
                shape = QgsGeometry.fromRect(box) if tolerance else QgsGeometry.fromPointXY(QgsPointXY(box.center()))
                indexes = _field_indexes(layer, None)
                request = QgsFeatureRequest().setFilterRect(box).setSubsetOfAttributes(indexes)
                rows = []
                for feature in layer.getFeatures(request):
                    geometry = feature.geometry()
                    if geometry is None or geometry.isNull() or not geometry.intersects(shape):
                        continue  # the rectangle filter of a provider is on bounding boxes
                    rows.append({'fid': feature.id(), 'attributes': _attributes(feature, indexes, layer.fields())})
                    if len(rows) > limit:
                        break
                if rows:
                    found.append({'layer_name': layer.name(), 'layer_kind': kind.value, 'features': rows[:limit],
                                  'truncated': len(rows) > limit})
            elif kind is LayerKind.RASTER:
                where = transform.transform(QgsPointXY(x, y))
                provider = layer.dataProvider()
                values = []
                for band in range(1, min(_safe(layer.bandCount, 0) or 0, MAX_IDENTIFY_BANDS) + 1):
                    value, ok = provider.sample(where, band)
                    if ok and isinstance(value, float) and math.isfinite(value):
                        values.append({'band': band, 'value': value})
                if values:
                    found.append({'layer_name': layer.name(), 'layer_kind': kind.value, 'values': values})
        except Exception as exc:  # a point outside the domain of a CRS, a provider that cannot answer
            logger.debug("identify_at: %s left out (%s)", layer.name(), exc)
            skipped.append(layer.name())
    return {'x': x, 'y': y, 'crs': _safe(point_crs.authid, '') or '', 'tolerance': tolerance, 'layers': found,
            'skipped': skipped}
