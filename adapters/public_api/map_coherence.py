# -*- coding: utf-8 -*-
"""The common rule for the layers the agent adds: where they go in the layer tree, and the style they start with.

Main thread only. ``core/agent/map_coherence.py`` decides (levels of the tree, the colour, the words); this module
reads the project and applies it. Every tool that brings a layer in calls ``settle``: the layer is placed by its
kind (points over lines over polygons over rasters, what a server draws at the bottom) and a vector layer starts in a
colour of the palette of FilterMate that no visible layer uses, in the variant that reads on what is under it, instead
of the random colour QGIS gives a new layer.

Nothing here has an undo of its own: the layer is one the turn added, so undoing the turn removes it, and redoing it
brings it back from its definition (style and place included, ``adapters/agent/turn_effects.py``). A layer of the
user is never restyled or moved by ``settle``.

``style_info``, ``style_digest`` and ``layer_colors`` read how any layer is drawn: describe_layer gives its colours, and
the state of the project the model is sent will tell its style (next slice).
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Sequence, Set

from ...core.agent import map_coherence as rule
from ...core.agent import palettes
try:
    from ...filtermate_core.domain.layer_kind import LayerKind
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.layer_kind import LayerKind
from .operations import layer_kind

logger = logging.getLogger('FilterMate.MapCoherence')

MAX_COLORS = 8  # of one layer, as read
ROLES = ('', 'backdrop', 'elevation', 'population', 'placed')
# The ids of the layers the tools of the agent added to the project: the undo of a turn takes those away, never one the
# user loaded while a tool was downloading or computing (``adapters/agent/turn_effects.EffectsRecorder.after_call``).
ADDED: Set[str] = set()


# --- reading the tree -------------------------------------------------------------------------------------------------

def _root():
    from qgis.core import QgsProject
    return QgsProject.instance().layerTreeRoot()


def _geometry_name(layer) -> str:
    from .layer_style import _geometry
    try:
        return _geometry(layer)
    except (RuntimeError, AttributeError):  # a layer going away
        return ''


def layer_level(layer, backdrop: bool = False) -> Optional[int]:
    """The level of a layer of the project in the tree order (``core/agent/map_coherence.py``)."""
    try:
        kind = layer_kind(layer)
        service = backdrop
        if not service and kind is LayerKind.RASTER:
            from .layer_style import _drawn_by_its_service
            service = _drawn_by_its_service(layer)
        geometry = _geometry_name(layer) if kind is LayerKind.VECTOR else ''
        return rule.level_of(kind.value, geometry, service)
    except (RuntimeError, AttributeError):
        return None


def node_level(node) -> Optional[int]:
    """The level of a node of the tree: a layer's, or what a group counts as (its topmost kind)."""
    from qgis.core import QgsLayerTree
    if QgsLayerTree.isGroup(node):
        return rule.group_level([node_level(child) for child in node.children()])
    layer = node.layer() if hasattr(node, 'layer') else None
    return layer_level(layer) if layer is not None else None


def tree_levels() -> List[Optional[int]]:
    """The levels of the top of the tree, from the first child down."""
    return [node_level(child) for child in _root().children()]


def tree_in_order() -> bool:
    """Whether the top of the tree reads from points down to the rasters and the basemaps."""
    return rule.in_order(tree_levels())


def _node_name(node) -> str:
    try:
        return str(node.name())
    except (RuntimeError, AttributeError):
        return ''


def _neighbours(layer) -> str:
    """Where a layer sits in the tree now, in words, from the nodes next to it."""
    try:
        node = _root().findLayer(layer.id())
        if node is None or node.parent() is None:
            return ''
        siblings = node.parent().children()
        at = siblings.index(node)
        above = _node_name(siblings[at - 1]) if at > 0 else ''
        below = _node_name(siblings[at + 1]) if at + 1 < len(siblings) else ''
    except (RuntimeError, AttributeError, ValueError):  # a tree that changes under the call: nothing is said of it
        return ''
    # "above" of place_words is the layer over it on the map, "below" the layer under it: the first child is on top.
    return rule.place_words(above, below)


# --- reading a style --------------------------------------------------------------------------------------------------

def _hex(color) -> str:
    try:
        return str(color.name()).lower() if color.isValid() else ''
    except (RuntimeError, AttributeError):
        return ''


def _symbol_color(symbol) -> str:
    """The colour that stands for a symbol: its most saturated one (the fill of a flat polygon, the stroke of a tinted
    one), never the grey of an outline."""
    if symbol is None:
        return ''
    candidates = [_hex(symbol.color())]
    try:
        for index in range(symbol.symbolLayerCount()):
            part = symbol.symbolLayer(index)
            for name in ('color', 'strokeColor'):
                getter = getattr(part, name, None)
                if callable(getter):
                    candidates.append(_hex(getter()))
    except (RuntimeError, AttributeError):
        pass
    best, strongest = '', -1.0
    for color in candidates:
        if not color:
            continue
        try:
            chroma = palettes.to_oklch(color)[1]
        except palettes.PaletteError:
            continue
        if chroma > strongest + 1e-6:
            best, strongest = color, chroma
    return best or next((color for color in candidates if color), '')


def _vector_colors(renderer) -> List[str]:
    """The colours of the symbols of a renderer. Each symbol is read while the category or the range that holds it is
    alive: ``categories()`` and ``ranges()`` give copies, and a symbol read after its copy went (2026-11-29, QGIS 3.22
    to 4.2) is a pointer to freed memory."""
    kind = str(renderer.type())
    colors: List[str] = []
    if kind == 'categorizedSymbol':
        colors = [_symbol_color(item.symbol()) for item in renderer.categories()]
    elif kind == 'graduatedSymbol':
        colors = [_symbol_color(item.symbol()) for item in renderer.ranges()]
    elif kind == 'RuleRenderer':
        colors = [_symbol_color(item.symbol()) for item in renderer.rootRule().descendants() if item.symbol() is not None]
    elif hasattr(renderer, 'symbol'):
        colors = [_symbol_color(renderer.symbol())]
    if not colors and hasattr(renderer, 'embeddedRenderer') and renderer.embeddedRenderer() is not None:
        return _vector_colors(renderer.embeddedRenderer())
    return [color for color in colors[:MAX_COLORS * 4] if color]


def _raster_colors(layer, renderer) -> List[str]:
    kind = str(renderer.type())
    if kind == 'singlebandpseudocolor':
        try:
            return [_hex(item.color) for item in renderer.shader().rasterShaderFunction().colorRampItemList()]
        except (RuntimeError, AttributeError):
            return []
    return []


def layer_colors(layer) -> List[str]:
    """The colours a layer is drawn in, ``#rrggbb``, without duplicates (``MAX_COLORS`` at most): the symbols of a
    vector layer, the colours of the ramp of a raster drawn in pseudocolor. Nothing for an image or a cloud."""
    try:
        renderer = layer.renderer()
        if renderer is None:
            return []
        kind = layer_kind(layer)
        found = _vector_colors(renderer) if kind is LayerKind.VECTOR else _raster_colors(layer, renderer)
    except (RuntimeError, AttributeError, TypeError):
        logger.debug('colours of a layer not read', exc_info=True)
        return []
    unique: List[str] = []
    for color in found:
        if color and color not in unique:
            unique.append(color)
    return unique[:MAX_COLORS]


def style_info(layer) -> Dict[str, Any]:
    """How a layer is drawn, as ``core.agent.map_coherence.style_words`` reads it: renderer, field, classes, colour,
    labels, opacity."""
    info: Dict[str, Any] = {}
    try:
        renderer = layer.renderer()
        if renderer is not None:
            info['renderer'] = str(renderer.type())
        colors = layer_colors(layer)
        if colors:
            info['color'] = colors[0]
        if layer_kind(layer) is LayerKind.VECTOR and renderer is not None:
            field = renderer.classAttribute() if hasattr(renderer, 'classAttribute') else ''
            if field:
                info['field'] = str(field)
            for name in ('categories', 'ranges'):
                if hasattr(renderer, name):
                    info['classes'] = len(getattr(renderer, name)())
            if layer.labelsEnabled():
                labeling = layer.labeling()
                info['labels'] = 'rules'
                if labeling is not None and labeling.type() == 'simple':
                    info['labels'] = str(labeling.settings().fieldName)[:40] or 'on'
        opacity = layer.opacity()
        if isinstance(opacity, (int, float)) and opacity < 1:
            info['opacity'] = round(float(opacity), 2)
    except (RuntimeError, AttributeError, TypeError):
        logger.debug('style of a layer not read', exc_info=True)
    return info


def style_digest(layer) -> str:
    """The style of a layer in a few words, for the state of the project; empty when there is none to tell (an image
    drawn by its server, a point cloud)."""
    kind = layer_kind(layer)
    if kind is LayerKind.POINT_CLOUD or layer_level(layer) == rule.BACKDROP:
        return ''
    return rule.style_words(style_info(layer))


# --- reading the map --------------------------------------------------------------------------------------------------

def _visible(node) -> bool:
    try:
        return bool(node.isVisible())
    except (RuntimeError, AttributeError):
        return False


def used_colors(exclude: Sequence[str] = ()) -> List[str]:
    """The dominant colours of the vector layers shown on the map, but ``exclude`` (layer ids)."""
    colors: List[str] = []
    for node in _root().findLayers():
        layer = node.layer()
        if layer is None or layer.id() in exclude or not _visible(node) or layer_kind(layer) is not LayerKind.VECTOR:
            continue
        colors.extend(layer_colors(layer))
    return colors


def map_variant(exclude: Sequence[str] = ()) -> str:
    """``light`` or ``dark``: what the data is drawn on. The first visible layer a server draws decides, from its name
    and its address; without one, the background colour of the project."""
    from qgis.core import QgsProject
    texts: List[str] = []
    for node in _root().findLayers():
        layer = node.layer()
        if layer is None or layer.id() in exclude or not _visible(node):
            continue
        if layer_level(layer) == rule.BACKDROP:
            try:
                texts.append(f"{layer.name()} {layer.source()}")
            except (RuntimeError, AttributeError):
                texts.append('')
    try:
        background = _hex(QgsProject.instance().backgroundColor()) or '#ffffff'
    except (RuntimeError, AttributeError):
        background = '#ffffff'
    return rule.backdrop_variant(texts, background)


def has_stored_style(layer) -> bool:
    """Whether the data brought a style of its own (a .qml beside the file, a style saved in the GeoPackage or the
    database): the style of a layer of the user, which is kept. QGIS says it by loading the default style again
    (the same style, nothing changes when there is none); the same answer in 3.22, 3.44 and 4.2."""
    try:
        answer = layer.loadDefaultStyle()
        return bool(answer[1]) if isinstance(answer, (list, tuple)) else bool(answer)
    except Exception:  # noqa: BLE001 - what cannot be told is not a style of the user: the layer starts styled
        logger.debug('stored style not read', exc_info=True)
        return False


# --- the rule ---------------------------------------------------------------------------------------------------------

def _style_vector(layer) -> str:
    """One colour of the palette that no visible layer uses, in the variant that reads here; the words for the
    answer. Empty when the layer has no geometry to draw."""
    from .style_design import design_style
    geometry = _geometry_name(layer)
    if not geometry:
        return ''
    variant = map_variant(exclude=(layer.id(),))
    color = rule.start_colors(used_colors(exclude=(layer.id(),)), variant)[0]
    look = rule.look_of(geometry)
    design_style(layer.id(), mode='single', color=color, look=look, variant=variant)
    return f"{color}, {look}, for a {variant} map"


def _style_raster(layer, role: str) -> str:
    from .layer_style import set_layer_style
    if role == 'elevation':
        set_layer_style(layer.id(), 'pseudocolor', ramp='terrain', cut=2)
        return 'terrain colours from low to high'
    variant = map_variant(exclude=(layer.id(),))
    ramp = 'Magma' if variant == 'dark' else 'YlOrRd'
    set_layer_style(layer.id(), 'pseudocolor', ramp=ramp, cut=2, minimum=0.5)
    try:  # the pixels with fewer than half a person stay transparent, the basemap shows through
        from qgis.core import QgsRasterTransparency
        renderer = layer.renderer()
        transparency = renderer.rasterTransparency() or QgsRasterTransparency()
        empty = QgsRasterTransparency.TransparentSingleValuePixel()
        empty.min, empty.max, empty.percentTransparent = -1e30, 0.5, 100.0
        transparency.setTransparentSingleValuePixelList([empty])
        renderer.setRasterTransparency(transparency)
        layer.triggerRepaint()
    except (RuntimeError, AttributeError, TypeError, ImportError):
        logger.debug('transparency of the empty pixels not set', exc_info=True)
    return f'{ramp} ramp over the people per pixel'


def note_added(layer) -> None:
    """``layer`` was added to the project by a tool: every tool that adds one itself, without ``settle``, says it here."""
    ADDED.add(layer.id())


def settle(layer, role: str = '', user_file: bool = False) -> str:
    """Add ``layer`` to the project where its kind goes in the tree, and give a vector layer or a raster its starting
    style; the words that tell the user and the model what was done.

    ``role``: ``backdrop`` (what a server draws: a basemap, a WMS or WMTS image), ``elevation`` and ``population``
    (rasters that start in colours), ``placed`` (placed only: the caller styled the layer itself); empty for any other
    layer, styled by its kind. ``user_file``: the layer reads a file or a table of the user, which may carry a style of
    its own and keeps it (``has_stored_style``); a layer downloaded or made here has none.

    The layer is in the project whatever happens to the style: a style that cannot be made is left out and logged.
    """
    from qgis.core import QgsProject
    if role not in ROLES:
        raise ValueError(f"role is one of {', '.join(repr(item) for item in ROLES)}")
    level = layer_level(layer, backdrop=role == 'backdrop')
    try:  # read before the layer joins the project: whatever fails here must not leave it without a node
        index = rule.insert_index(level, tree_levels()) if level is not None else 0
    except Exception:  # noqa: BLE001 - at the top, where QGIS would put it
        logger.warning('place of %s not found', layer.name(), exc_info=True)
        index = 0
    QgsProject.instance().addMapLayer(layer, False)
    note_added(layer)
    _root().insertLayer(index, layer)
    placed = _neighbours(layer)
    styled = ''
    if role == 'placed' or level is None:
        return rule.Arranged(placed, '').words()
    try:
        if role in ('elevation', 'population'):
            styled = _style_raster(layer, role)
        elif level in (rule.POINT, rule.LINE, rule.POLYGON) and not (user_file and has_stored_style(layer)):
            styled = _style_vector(layer)
    except Exception:  # noqa: BLE001 - a style that fails must not lose the layer the user asked for
        logger.warning('starting style of %s not set', layer.name(), exc_info=True)
        styled = 'with nothing: its starting style could not be made, style it when asked'
    return rule.Arranged(placed, styled).words()


# --- what the agent offers after a request ----------------------------------------------------------------------------

def advice_rows(rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """``rows`` (the layers as the state of the project lists them, top first) with what the suggestions of
    ``core/agent/map_advice.py`` read of each layer: its geometry, its dominant colour, whether it shows labels, the
    field that holds its names, and whether a server draws it."""
    from qgis.core import QgsProject
    from ...core.agent.map_advice import name_field
    project = QgsProject.instance()
    enriched: List[Dict[str, Any]] = []
    for row in rows:
        layer = project.mapLayer(str(row.get('layer_id') or ''))
        extra: Dict[str, Any] = {}
        if layer is not None:
            try:
                kind = layer_kind(layer)
                extra['backdrop'] = layer_level(layer) == rule.BACKDROP
                if kind is LayerKind.VECTOR:
                    colors = layer_colors(layer)
                    extra.update(geometry=_geometry_name(layer), color=colors[0] if colors else '',
                                 single=str(layer.renderer().type()) == 'singleSymbol',
                                 labels=bool(layer.labelsEnabled()),
                                 name_field=name_field([field.name() for field in layer.fields()]))
            except (RuntimeError, AttributeError):
                logger.debug('a layer left out of the suggestions', exc_info=True)
        enriched.append({**row, **extra})
    return enriched


def better_crs() -> Optional[Dict[str, str]]:
    """The CRS ``suggest_crs`` recommends for the data in view when the one of the project is a poor fit (the one of a
    web basemap, degrees, or one whose area of use leaves out part of the data); None when the map's is fine, or
    when there is nothing to say (no layer with an extent, no map)."""
    from .project_control import suggest_crs
    try:
        answer = suggest_crs(None, 'general')
    except ValueError:  # no extent to judge: nothing is said
        return None
    except Exception:  # noqa: BLE001 - a suggestion is never worth a failed turn
        logger.debug('crs suggestion not made', exc_info=True)
        return None
    best = answer.get('recommendation') or {}
    current = str(answer.get('current') or '')
    poor = answer.get('current_assessment', {}).get('status') == 'unsuitable' or current in ('EPSG:4326', 'EPSG:3857')
    if best.get('action') != 'change' or not poor or not best.get('crs') or best.get('crs') == current:
        return None
    return {'crs': str(best['crs']), 'name': str(best.get('name') or ''), 'current': current}
