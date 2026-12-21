# -*- coding: utf-8 -*-
"""The buttons of the EXPLORING rail a user may hide, by the short name of the setting.

The names and the rule (which ones can be hidden) are plain Python in ``core/domain/exploring_tools.py``; here is what
each name stands for in the dock (the object name of its Qt button, one table for the three kinds of layer) and the
words that name it, for the right-click menu of the rail and for the cards of the setup.
"""
from __future__ import annotations

from typing import Dict
import re

from qgis.PyQt.QtCore import QCoreApplication

from ...core.domain import exploring_tools as tools

# Shared by the three kinds: the buttons of the dock itself (the others are built by coverage_dock_extras).
ZOOM = 'pushButton_exploring_zoom'
SELECTING = 'pushButton_checkable_exploring_selecting'  # sync (vector), preview (raster, point cloud)
IDENTIFY = 'pushButton_exploring_identify'  # identify (vector), the class pipette (point cloud)
RESET = 'pushButton_exploring_reset_layer_properties'
STREAM_COPY = 'pushButton_exploring_stream_copy'

BUTTONS: Dict[str, Dict[str, str]] = {
    tools.VECTOR: {
        'zoom': ZOOM,
        'sync': SELECTING,
        'identify': IDENTIFY,
        'follow': 'pushButton_checkable_exploring_tracking',
        'link': 'pushButton_checkable_exploring_linking_widgets',
        'more': 'pushButton_exploring_vector_more',
        'reset': RESET,
    },
    tools.RASTER: {
        'zoom': ZOOM,
        'preview': SELECTING,
        'pipette': 'pushButton_checkable_exploring_raster_pipette',
        'detector': 'pushButton_checkable_exploring_raster_detector',
        'similar': 'pushButton_checkable_exploring_raster_similar',
        'link': 'pushButton_checkable_exploring_raster_link',
        'more': 'pushButton_exploring_raster_more',
        'reset': RESET,
    },
    tools.POINT_CLOUD: {
        'zoom': ZOOM,
        'preview': SELECTING,
        'identify': IDENTIFY,
        'object': 'pushButton_checkable_exploring_point_cloud_object',
        'value_pipette': 'pushButton_checkable_exploring_point_cloud_value_pipette',
        'zone': 'pushButton_checkable_exploring_point_cloud_zone',
        'more': 'pushButton_exploring_point_cloud_more',
        'reset': RESET,
    },
}

# These commands start in More tools and can also be pinned to the rail by a project.
VECTOR_SHORTCUTS = {
    'rectangle': 'pushButton_exploring_vector_rectangle',
    'polygon': 'pushButton_exploring_vector_polygon',
    'freehand': 'pushButton_exploring_vector_freehand',
    'radius': 'pushButton_exploring_vector_radius',
    'select_expression': 'pushButton_exploring_vector_select_expression',
    'invert_selection': 'pushButton_exploring_vector_invert_selection',
    'clear_selection': 'pushButton_exploring_vector_clear_selection',
    'selection_table': 'pushButton_exploring_vector_selection_table',
}
SHORTCUTS = {
    tools.VECTOR: {'reset': RESET, **VECTOR_SHORTCUTS},
    tools.RASTER: {'reset': RESET, 'zone': 'pushButton_checkable_exploring_raster_zone',
                   'clear_zone': 'pushButton_exploring_raster_clear_zone'},
    tools.POINT_CLOUD: {'reset': RESET, 'profile': 'pushButton_exploring_point_cloud_profile',
                        'view_3d': 'pushButton_exploring_point_cloud_3d'},
}
LAYOUT_BUTTONS = {kind: {**BUTTONS[kind], **SHORTCUTS[kind], 'stream_copy': STREAM_COPY} for kind in tools.KINDS}


def usual_order(kind):
    """The names of ``LAYOUT_BUTTONS[kind]`` as the rail lines them up when no order is saved.

    The order of the rail itself (``rail_rank``): the commands of More tools and the local copy stand just above
    More, Reset under it. The order of the table is not that one: taken for it, a button dropped where the
    table already had it was not moved, and writing the order moved buttons nobody had touched.
    """
    from ..layout.mockup_layout import rail_rank
    names = list(LAYOUT_BUTTONS.get(kind, ()))
    return [names[index] for index in rail_rank([LAYOUT_BUTTONS[kind][name] for name in names])]


def layout_hidden(kind, hidden, shortcuts=()):
    """Keep the saved visibility of the established rail and require an explicit pin for shortcuts."""
    optional = SHORTCUTS.get(kind, {}).keys()
    return frozenset((set(hidden) - optional) | (optional - set(shortcuts)))


# The buttons that start a tool on the map: when the button goes, the tool is put down (a tool on the map with no
# button to show it, nor to put it off, would stay on the map unseen). The other toggles (sync, follow, link,
# preview) are modes of the layer: they keep their state while their button is hidden (audit 24/11 #10), and
# nothing turns a tool or a mode on again while its button is hidden.
MAP_TOOLS = frozenset({'identify', 'pipette', 'detector', 'similar', 'object', 'value_pipette', 'zone'})
MODES = frozenset({'sync', 'follow', 'link', 'preview'})


def icon_name(kind: str, key: str) -> str:
    """The drawing of a button of the rail of ``kind`` (``ui/styles/mockup_design.py``). The margin of a panel has
    those of Zoom, Follow, Identify and More (``ui/widgets/action_margin.py``), held to these by its tests."""
    name = {'sync': 'select', 'follow': 'track', 'pipette': 'class_pipette',
            'object': 'detector', 'link': 'link', 'reset': 'reset_props'}.get(key, key)
    if key == 'identify' and kind == tools.POINT_CLOUD:
        name = 'class_pipette'
    if key == 'preview' and kind == tools.POINT_CLOUD:
        name = 'live_preview'
    if key == 'link' and kind == tools.RASTER:
        name = 'zone'
    return name


def tool_icon(kind: str, key: str, dark: bool = False):
    """Draw from the requested kind, independently of the kind currently shown on the rail."""
    from ..styles.mockup_design import render_icon
    return render_icon(icon_name(kind, key), dark)


def _tr(text: str) -> str:
    return QCoreApplication.translate("ExploringTools", text)


def labels(kind: str) -> Dict[str, str]:
    """The name of each button of the rail of ``kind`` in words, for a menu and a card (one short line each)."""
    if kind == tools.RASTER:
        return {
            'zoom': _tr("Zoom to the selected pixels"),
            'preview': _tr("Preview: hide the pixels outside the selection"),
            'pipette': _tr("Pipette: select the pixels like the one clicked"),
            'detector': _tr("Object detector"),
            'similar': _tr("Similar objects"),
            'link': _tr("Link the range to the style"),
            'more': _tr("More tools (always shown)"),
            'reset': _tr("Reset the raster selection"),
        }
    if kind == tools.POINT_CLOUD:
        return {
            'zoom': _tr("Zoom to the layer"),
            'preview': _tr("Live preview: show only the points kept"),
            'identify': _tr("Class pipette"),
            'object': _tr("Object detector"),
            'value_pipette': _tr("Value pipette"),
            'zone': _tr("Zone"),
            'more': _tr("More tools (always shown)"),
            'reset': _tr("Reset the point cloud criteria"),
        }
    return {
        'zoom': _tr("Zoom to the selected features"),
        'sync': _tr("Keep the map selection and the widgets in sync"),
        'identify': _tr("Identify the selected features"),
        'follow': _tr("Follow the features on the map"),
        'link': _tr("Link the single and multiple selections"),
        'more': _tr("More tools (always shown)"),
        'reset': _tr("Reset the layer properties"),
    }


def menu_title() -> str:
    return _tr("Tools shown for this type of layer")


def project_labels(kind: str) -> Dict[str, str]:
    """The common edit command can recover every button, including the 'more' menu."""
    words = labels(kind)
    words["more"] = re.sub(r"\s*[(（].*?[)）]", "", words.get("more", ""))
    translate = QCoreApplication.translate
    context = "CoverageDockExtras"
    if kind == tools.VECTOR:
        words.update(rectangle=translate(context, "Rectangle"), polygon=translate(context, "Polygon"),
                     freehand=translate(context, "Freehand"), radius=translate(context, "Radius"),
                     select_expression=translate(context, "Select by expression…"),
                     invert_selection=translate(context, "Invert the selection"),
                     clear_selection=translate(context, "Clear the selection"),
                     selection_table=translate(context, "Attribute table of the selection"))
    elif kind == tools.RASTER:
        words.update(zone=translate(context, "Zone"), clear_zone=translate(context, "Clear the zone"))
    elif kind == tools.POINT_CLOUD:
        words.update(profile=translate(context, "Elevation profile"), view_3d=translate(context, "3D view"))
    words['stream_copy'] = translate(context, "Local copy")
    return words
