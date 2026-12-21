# -*- coding: utf-8 -*-
"""
FilterMate 5 design (mockup "FilterMate 5.0 — Exploring adaptatif").

One place for the look of the dock:

* Color tokens, dark (the mockup) and light (same structure, light surfaces),
  substituted into ``resources/styles/mockup.qss`` which is appended last to
  the dock stylesheet, so it wins over the older rules.
* Layer kind colors (vector blue, raster amber, point cloud teal) used by the
  badge, the layer cards and the target lists.
* The stroke icons of the mockup, drawn in the text color of the theme and
  served by :class:`IconManager` in place of the PNG files they replace.
* The badge stylesheets (backend / layer kind, favorites).
* The spacing scale (:data:`SPACING`), shared by mockup.qss (``{fm_edge}``...)
  and ``ui/layout/mockup_layout.py``.

Pure functions except :func:`render_icon`, which needs QtSvg.
"""
import logging
import math
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

FONT_FAMILY = "IBM Plex Sans"
MONO_FAMILY = "IBM Plex Mono"

TOKENS: Dict[str, Dict[str, str]] = {
    'dark': {
        'fm_bg': '#1c1c1c',            # dock background
        'fm_header': '#202020',        # title strip, action bar
        'fm_rail': '#262626',          # icon rails
        'fm_group': '#242424',         # collapsible groups
        'fm_group_on': '#272727',      # checked group
        'fm_group_border': '#343434',
        'fm_group_border_on': '#4a4a4a',
        'fm_field': '#333333',         # combos, line edits, spin boxes
        'fm_field_border': '#3d3d3d',
        'fm_field_hover': '#4a4a4a',
        'fm_list': '#2a2a2a',          # lists and item views
        'fm_text': '#e8e8e8',
        'fm_text_muted': '#a9a9a9',
        'fm_text_disabled': '#6f6f6f',
        'fm_hover': '#353535',         # rail button hover
        'fm_active': '#3a4656',        # checked rail button / selected chip
        'fm_active_border': '#5b7391',
        'fm_accent': '#8fc3f5',        # check boxes, focus, links
        'fm_accent_text': '#141414',
        'fm_section': '#262626',       # FILTERING / EXPORTING / CONFIGURATION headers
        'fm_section_border': '#333333',
        'fm_section_on': '#c8434a',    # open section outline (mockup red)
        'fm_danger': '#e57373',
        'fm_scroll': '#4a4a4a',
        'fm_icon': '#e6e6e6',
        # Selection strip between EXPLORING and FILTERING, tinted with the source layer kind.
        'fm_strip_vector_bg': '#1d2630',
        'fm_strip_vector_border': '#2f4258',
        'fm_strip_vector_text': '#6fb1f0',
        'fm_strip_raster_bg': '#2b251b',
        'fm_strip_raster_border': '#4d3f26',
        'fm_strip_raster_text': '#f0b35a',
        'fm_strip_point_cloud_bg': '#1f2b28',
        'fm_strip_point_cloud_border': '#2f4a43',
        'fm_strip_point_cloud_text': '#4fd1b0',
    },
    'light': {
        'fm_bg': '#f3f3f3',
        'fm_header': '#ebebeb',
        'fm_rail': '#e4e4e4',
        'fm_group': '#fafafa',
        'fm_group_on': '#ffffff',
        'fm_group_border': '#d9d9d9',
        'fm_group_border_on': '#bdbdbd',
        'fm_field': '#ffffff',
        'fm_field_border': '#cfcfcf',
        'fm_field_hover': '#9e9e9e',
        'fm_list': '#ffffff',
        'fm_text': '#1f1f1f',
        'fm_text_muted': '#5f5f5f',
        'fm_text_disabled': '#a0a0a0',
        'fm_hover': '#d6d6d6',
        'fm_active': '#d3e3f5',
        'fm_active_border': '#7fa6d1',
        'fm_accent': '#2f6db5',
        'fm_accent_text': '#ffffff',
        'fm_section': '#e4e4e4',
        'fm_section_border': '#d0d0d0',
        'fm_section_on': '#c8434a',
        'fm_danger': '#c62828',
        'fm_scroll': '#b5b5b5',
        'fm_icon': '#2e2e2e',
        # Same tints on a light background; darker texts keep a 4.5:1 contrast.
        'fm_strip_vector_bg': '#e7f0fa',
        'fm_strip_vector_border': '#a9c8ea',
        'fm_strip_vector_text': '#1d5b99',
        'fm_strip_raster_bg': '#fbf1e1',
        'fm_strip_raster_border': '#e3c38f',
        'fm_strip_raster_text': '#7f5210',
        'fm_strip_point_cloud_bg': '#e2f5ef',
        'fm_strip_point_cloud_border': '#96d4c1',
        'fm_strip_point_cloud_text': '#146a55',
    },
}

# One spacing scale for the whole dock, in logical pixels.
SPACING: Dict[str, int] = {
    'fm_edge': 8,    # dock edge -> every block (header, EXPLORING, sections, action bar)
    'fm_block': 8,   # between two blocks: header, EXPLORING, each section header, action bar
    'fm_gap': 6,     # between two widgets: rows, fields of a row, groups, rail -> widgets
    'fm_inset': 8,   # group border -> its widgets
    'fm_band': 34,   # section header and collapsed group height (title band)
}

HEADER_BADGE_HEIGHT = 24  # backend / layer kind and favorites badges

# Layer kinds of the mockup: badge background, and the dot / square shape.
KIND_COLORS = {
    'vector': '#6fb1f0',
    'raster': '#f0b35a',
    'point_cloud': '#4fd1b0',
}
BADGE_TEXT = '#141414'

# Stroke icons of the mockup, 24 x 24 view box, ``currentColor`` = theme icon color.
ICON_BODIES: Dict[str, str] = {
    'edit': '<path d="M4 20l5-1 11-11-4-4L5 15zM14 6l4 4M5 15l4 4"/>',
    'grip': '<circle cx="9" cy="5" r="1"/><circle cx="15" cy="5" r="1"/>'
            '<circle cx="9" cy="12" r="1"/><circle cx="15" cy="12" r="1"/>'
            '<circle cx="9" cy="19" r="1"/><circle cx="15" cy="19" r="1"/>',
    'up': '<path d="M12 20V4M5 11l7-7 7 7"/>',
    'fold': '<path d="M5 9l7 7 7-7"/>',
    'unfold': '<path d="M9 5l7 7-7 7"/>',
    'close': '<path d="M6 6l12 12M18 6L6 18"/>',
    'chain': '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 '
             '5.7 5.7l1-1"/>',
    'unchain': '<path d="M12 17.7l-1 1a4 4 0 0 1-5.7-5.7l3-3"/><path d="M12 6.3l1-1a4 4 0 0 1 5.7 5.7l-3 3"/>',
    'list': '<path d="M9 6h11M9 12h11M9 18h11M4 6h1M4 12h1M4 18h1"/>',
    'window': '<path d="M3 5h18v14H3zM3 9h18M9 9v10"/>',  # the panels window, at the end of the row of tabs
    # What a layer holds, beside its name in the card of a widget
    'layer_polygon': '<path d="M5 6l12-2 3 12-11 4z"/>',
    'layer_line': '<path d="M3 18l6-9 6 5 6-9"/>',
    'layer_point': '<circle cx="7" cy="8" r="2"/><circle cx="17" cy="6" r="2"/><circle cx="12" cy="17" r="2"/>',
    'layer_table': '<rect x="4" y="5" width="16" height="14" rx="1"/><path d="M4 10h16M10 5v14"/>',
    'layer_raster': '<path d="M4 4h16v16H4zM4 9.3h16M4 14.7h16M9.3 4v16M14.7 4v16"/>',
    'layer_cloud': '<path d="M5 8h.01M10 5h.01M15 8h.01M19 6h.01M7 13h.01M12 11h.01M17 13h.01M5 18h.01M10 17h.01'
                   'M14 19h.01M19 18h.01" stroke-width="2.4"/>',
    # The margin of the upper panel of a duo (ui/widgets/action_margin.py)
    'zoom_choice': '<path d="M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13zM15.5 15.5L21 21M10.5 7.5v6M7.5 10.5h6"/>',
    'follow': '<path d="M3 8V3h5M16 3h5v5M21 16v5h-5M8 21H3v-5M12 9v6M9 12h6"/>',
    'pick': '<path d="M4 4h12v12H4zM13 13l8 3-3.5 1.5L16 21z"/>',
    'drop': '<path d="M14 4l6 6M12 6l6 6M15 9l-8.5 8.5L3 21l1-4.5L12.5 8"/>',
    'draw_zone': '<path d="M4 7l7-3 9 5-2 10-11 1z"/>',
    'outline_object': '<path d="M12 3v3M12 18v3M3 12h3M18 12h3M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z"/>',
    'find_alike': '<path d="M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM17 14v6M14 17h6"/>',
    'cut_place': '<path d="M3 19h18M5 19v-6l4-4 4 4v6M17 19V9M14.5 11a2.5 3.5 0 1 0 5 0 2.5 3.5 0 1 0-5 0"/>',
    'layer_add': '<path d="M12 3l9 5-9 5-9-5zM3 13l9 5 9-5M19 17v5M16.5 19.5h5"/>',
    'down': '<path d="M12 4v16M5 13l7 7 7-7"/>',
    'done': '<path d="M4 12l5 5L20 6"/>',
    'zone': '<rect x="3" y="5" width="18" height="14" rx="1" stroke-dasharray="2.5 2"/><path d="M8 19V5"/><path d="M3 10h18"/>',
    'rectangle': '<rect x="4" y="5" width="16" height="14" stroke-dasharray="2.5 2"/>',
    'polygon': '<path d="m4 8 8-4 8 5-2 10H7z" stroke-dasharray="2.5 2"/>',
    'freehand': '<path d="M4 13c4-3 1-8 7-8 5 0 2 5 6 6 6 2 2 8-2 8H8c-5 0-7-3-4-6z" stroke-dasharray="2.5 2"/>',
    'radius': '<circle cx="12" cy="12" r="8" stroke-dasharray="2.5 2"/><path d="M12 12h8"/>',
    'select_expression': '<path d="M9 4H5v16h4m6-16h4v16h-4m-5-5 4-6m-4 0 4 6"/>',
    'invert_selection': '<path d="M4 5h16v14H4zM4 19 20 5"/><path d="M6 8h6m-3 7h6"/>',
    'clear_selection': '<path d="M4 5h16v14H4z" stroke-dasharray="2.5 2"/><path d="m9 9 6 6m0-6-6 6"/>',
    'selection_table': '<path d="M3 5h18v14H3zM3 10h18m-18 4h18M10 5v14"/>',
    'clear_zone': '<path d="M4 5h16v14H4z" stroke-dasharray="2.5 2"/><path d="M8 12h8"/>',
    'profile': '<path d="M2 18l5-7 4 4 4-8 7 11M2 21h20"/>',
    'view_3d': '<path d="M12 2l9 5v10l-9 5-9-5V7zM12 12l9-5M12 12L3 7M12 12v10"/>',
    'stream_copy': '<path d="M12 3v11M7.5 9.5L12 14l4.5-4.5M4 15v4.5h16V15"/>',
    'detector': '<path d="M7 5c3-2.5 8-2 10.5 1 2 2.5 1.5 6.5-.5 9S11 20 8 18.5 3 13.5 3.5 10 5.5 6.3 7 5z" stroke-dasharray="2.5 2"/><path d="M11 9v6M8 12h6"/>',
    'similar': '<path d="M4 9c0-2.5 2-4 4.5-4S13 6.5 13 9s-2 4.5-4.5 4.5S4 11.5 4 9z"/><path d="M11 16c0-2 1.7-3.5 3.8-3.5S19 14 19 16s-1.8 3.5-4.2 3.5S11 18 11 16z"/>',
    'value_pipette': '<path d="M20.5 3.5a2.1 2.1 0 0 0-3 0L14 7l-1.5-1.5-1.5 1.5 1.5 1.5L4 16v4h4l7.5-7.5L17 14l1.5-1.5L17 11l3.5-3.5a2.1 2.1 0 0 0 0-3z"/>'
                     '<path d="M3 3v8M3 3h2M3 5.5h2M3 8h2M3 10.5h2"/>',
    'identify': '<circle cx="12" cy="12" r="7"/><path d="M12 2v4M12 18v4M2 12h4M18 12h4"/>',
    'zoom': '<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5L21 21M10.5 8v5M8 10.5h5"/>',
    'select': '<rect x="3" y="3" width="13" height="11" stroke-dasharray="2.5 2"/><path d="M12 10l8 3.2-3.4 1.2L15.4 18z"/>',
    'track': '<path d="M3 8V4h4M17 4h4v4M21 16v4h-4M7 20H3v-4"/><circle cx="11.5" cy="11.5" r="3.5"/>'
             '<path d="M14 14l2.5 2.5"/>',
    'link': '<rect x="3" y="7" width="11" height="11" rx="2"/><rect x="10" y="3" width="11" height="11" rx="2"/>',
    'reset_props': '<circle cx="12" cy="12" r="8"/><path d="M6.5 6.5l11 11"/>',
    'source_layer': '<path d="M12 3l9 5-9 5-9-5z"/><path d="M3 13l9 5 9-5"/>',
    'layers': '<path d="M12 3l9 5-9 5-9-5z"/><path d="M3 12l9 5 9-5M3 16l9 5 9-5"/>',
    'combine': '<path d="M7 4v6M4 7h6M17 10v6M14 13h6M9 15v6M6 18h6"/>',
    'predicates': '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 010 18M12 3a14 14 0 000 18"/>',
    'buffer': '<circle cx="12" cy="12" r="3"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="9"/>',
    'buffer_type': '<path d="M4 12h6"/><circle cx="14" cy="12" r="6"/><path d="M14 6v12"/>',
    'filter': '<path d="M3 4h18l-7 8v6l-4 2v-8z"/>',
    'undo': '<path d="M9 14L4 9l5-5"/><path d="M4 9h11a5 5 0 010 10h-3"/>',
    'redo': '<path d="M15 14l5-5-5-5"/><path d="M20 9H9a5 5 0 000 10h3"/>',
    'unfilter': '<path d="M3 4h18l-7 8v6l-4 2v-8z"/><path d="M16 16l5 5M21 16l-5 5"/>',
    'export': '<path d="M12 15V3M7 8l5-5 5 5"/><path d="M5 13v7h14v-7"/>',
    'reset_all': '<path d="M12 21s-6-5.5-6-11a6 6 0 0112 0c0 5.5-6 11-6 11z"/><path d="M4 4l16 16"/>',
    'agent': '<path d="M4 5h16v11H9l-5 4z"/><path d="M8 9h8M8 12h5"/>',
    # Keep the section's chat glyph; the welcome and activity indicator use the user's network mark.
    'agent_network': '<path d="M5 5l14 14M19 5L5 19" stroke-width="1.2"/>'
             '<circle cx="5" cy="5" r="2.2" fill="#3884d4" stroke="none"/>'
             '<circle cx="19" cy="5" r="2.2" fill="#d95d65" stroke="none"/>'
             '<circle cx="5" cy="19" r="2.2" fill="#ba7b1e" stroke="none"/>'
             '<circle cx="19" cy="19" r="2.2" fill="#248c68" stroke="none"/>'
             '<circle cx="12" cy="12" r="3.1" fill="currentColor" stroke="none"/>',
    'agent_send': '<path d="M4 12l16-8-6 16-3-6z"/><path d="M11 14l9-10"/>',
    'agent_propose': '<path d="M3 6l2 2 3-4M11 6h10M3 12l2 2 3-4M11 12h10M3 18l2 2 3-4M11 18h10"/>',
    # Auto: two arrows, apart from Act (one, 'play') and Push (a bolt).
    'agent_auto': '<path d="M3 5l8 7-8 7z"/><path d="M13 5l8 7-8 7z"/>',
    'agent_push': '<path d="M13 2L3 14h8l-1 8 11-12h-8z"/>',
    'agent_queue': '<path d="M4 6h16M4 12h7M4 18h7"/><circle cx="17" cy="16" r="5"/>'
                   '<path d="M17 13v3l2 1"/>',
    'agent_microphone': '<rect x="9" y="3" width="6" height="12" rx="3"/><path d="M6 10v2a6 6 0 0 0 12 0v-2M12 18v3M9 21h6"/>',
    'agent_stop': '<rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor"/>',
    'history': '<path d="M3 10a9 9 0 1 1 1.8 7.4M3 4v6h6"/><path d="M12 7v5l3 2"/>',
    'effort': '<path d="M4 19a9 9 0 1 1 16 0M12 4v2M5.6 7l1.5 1.5M18.4 7l-1.5 1.5M3 13h2M19 13h2"/>'
              '<path d="M12 13l4-4"/><circle cx="12" cy="13" r="1.5"/>',
    'new_conversation': '<path d="M12 4H4v16l5-4h11v-5"/><path d="M17 2v8M13 6h8"/>',
    'recipes': '<path d="M4 4h16v16H7a3 3 0 0 1 0-6h13M4 4v13"/><path d="M10 7l5 2.5-5 2.5z"/>',
    'save': '<path d="M4 3h13l4 4v14H3V3z"/><path d="M7 3v6h10V3M7 21v-8h10v8"/>',
    'play': '<path d="M8 4l12 8-12 8z"/>',
    'refresh': '<path d="M20 7v5h-5M4 17v-5h5M5.2 7a8 8 0 0 1 13.2-1L20 8M4 16l1.6 2a8 8 0 0 0 13.2-1"/>',
    'trash': '<path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7"/>',
    'help': '<circle cx="12" cy="12" r="9"/><path d="M9.5 9a2.5 2.5 0 1 1 3.8 2.1c-1.3.8-1.3 1.4-1.3 2.4M12 17h0"/>',
    'compare': '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M12 2v20M6 12l3-3M6 16l3-3M15 8h3M15 12h3M15 16h3"/>',
    'more': '<circle cx="5" cy="12" r="1.4" fill="currentColor"/><circle cx="12" cy="12" r="1.4" fill="currentColor"/>'
            '<circle cx="19" cy="12" r="1.4" fill="currentColor"/>',
    # The button of the agent's menu: the dots of 'more', larger, to be found at a glance (5.1.4).
    'agent_more': '<circle cx="5.5" cy="12" r="2.1" fill="currentColor" stroke="none"/>'
                  '<circle cx="12" cy="12" r="2.1" fill="currentColor" stroke="none"/>'
                  '<circle cx="18.5" cy="12" r="2.1" fill="currentColor" stroke="none"/>',
    'settings': '<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/>'
                '<circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>',
    'projection': '<circle cx="12" cy="12" r="9"/><path d="M12 3v18M3 12h18"/><circle cx="12" cy="12" r="4"/>',
    'styles': '<path d="M14 4l6 6-8 8-6-6z"/><path d="M6 12l-2 8 8-2"/>',
    'datatype': '<path d="M6 3h9l5 5v13H6z"/><path d="M14 3v6h6"/><path d="M10 14l-2 2 2 2M14 14l2 2-2 2"/>',
    'folder': '<path d="M3 6h6l2 2h10v11H3z"/>',
    'zip': '<rect x="4" y="3" width="16" height="18" rx="1"/><path d="M12 3v2M12 7v2M12 11v2"/>'
           '<rect x="10" y="13" width="4" height="4"/>',
    'centroid': '<rect x="4" y="4" width="16" height="16" rx="1"/><circle cx="12" cy="12" r="2" fill="currentColor"/>',
    'class_pipette': '<path d="M20.5 3.5a2.1 2.1 0 0 0-3 0L14 7l-1.5-1.5-1.5 1.5 1.5 1.5L4 16v4h4l7.5-7.5L17 14l1.5-1.5L17 11l3.5-3.5a2.1 2.1 0 0 0 0-3z"/>',
    'pixel_picker': '<rect x="3" y="3" width="18" height="18" rx="1"/><path d="M9 3v18M15 3v18M3 9h18M3 15h18"/>'
                    '<rect x="9" y="9" width="6" height="6" fill="currentColor"/>',
    'preview': '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    # 2026-10-18: an eye over a few points, no longer the same drawing as 'track'.
    'live_preview': '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="9" cy="12" r="1.2"/>'
                    '<circle cx="12.5" cy="10.2" r="1.2"/><circle cx="14.8" cy="13.6" r="1.2"/>',
    # Collapse arrows of the groups (QGIS draws them dark in every theme: invisible on the dark dock).
    'group_expand': '<path d="M9 6l7 6-7 6z" fill="currentColor"/>',
    'group_collapse': '<path d="M6 9l6 7 6-7z" fill="currentColor"/>',
    'star': '<path d="M12 3l2.8 5.8 6.2.9-4.5 4.4 1.1 6.2L12 17.4 6.4 20.3l1.1-6.2L3 9.7l6.2-.9z" fill="currentColor"/>',
    # The buttons of the rows of a panel, by what the widget does (core/modules/model.py row_icon): a slider for
    # a range, a list to tick for values, and the shape of a chart.
    'widget_range': '<path d="M2.5 12h3M11.5 12h1M18.5 12h3"/><circle cx="8.5" cy="12" r="3"/>'
                    '<circle cx="15.5" cy="12" r="3"/>',
    'widget_values': '<path d="M3.5 6.5l1.7 1.7L8.5 4.5M12 6.5h9M12 12h9M3.5 17.5l1.7 1.7 3.3-3.7M12 17.5h9"/>'
                     '<rect x="3.5" y="10" width="4.5" height="4.5" rx="1"/>',
    'chart_bars': '<path d="M4 3v18"/><rect x="4" y="5" width="11" height="3.5"/>'
                  '<rect x="4" y="10.25" width="16" height="3.5"/><rect x="4" y="15.5" width="7" height="3.5"/>',
    'chart_columns': '<path d="M3 20h18"/><rect x="5" y="10" width="3.5" height="10"/>'
                     '<rect x="10.25" y="4" width="3.5" height="16"/><rect x="15.5" y="13" width="3.5" height="7"/>',
    'chart_histogram': '<path d="M3 20h18M4 20v-6h4v-6h4v-4h4v9h4v7M8 14v6M12 8v12M16 13v7"/>',
    'chart_pie': '<circle cx="12" cy="12" r="9"/><path d="M12 3v9l6.4 6.4M12 12H3"/>',
    # What the panels of a user are about (core/modules/icons.py): the themes of the grid of icons, read from 16 px.
    'map': '<path d="M3 6l6-2.5L15 6l6-2.5V18l-6 2.5L9 18l-6 2.5zM9 3.5V18M15 6v14.5"/>',
    'add': '<circle cx="12" cy="12" r="9"/><path d="M12 7.5v9M7.5 12h9"/>',
    'theme_parcel': '<path d="M3 5l10-2 8 4-2 13-14 1zM4 13l16 .5M13 3l-1 10.2M9 13.2l1 7.4"/>',
    'theme_boundary': '<path d="M4 4h16v16H4z"/><path d="M12 4l-2.5 5 5 6L12 20" stroke-dasharray="2.5 2.2"/>',
    'theme_zoning': '<path d="M3 3h7v7H3zM3 14h7v7H3zM14 3h7v18h-7zM14 10l7-7M14 17l7-7M17 21l4-4"/>',
    'theme_building': '<path d="M5 21V3h9v18M14 9h5v12M2.5 21h19M8 7.5h3M8 12h3M8 16.5h3"/>',
    'theme_house': '<path d="M3 11.5L12 4l9 7.5M5.5 9.5V20h13V9.5M10 20v-6h4v6"/>',
    'theme_pin': '<path d="M12 21.5S5 15 5 9.5a7 7 0 0 1 14 0C19 15 12 21.5 12 21.5z"/>'
             '<circle cx="12" cy="9.5" r="2.5"/>',
    'theme_relief': '<path d="M2 20L9 6l4.5 8.5L16.5 10 22 20zM6.5 11l2.5 2 2.6-2"/>',
    'theme_worksite': '<path d="M10.5 3h3L18.5 20h-13zM8.8 9h6.4M7.3 14.5h9.4M3 20h18"/>',
    'theme_water': '<path d="M12 3s6.5 7 6.5 11.5a6.5 6.5 0 0 1-13 0C5.5 10 12 3 12 3z"/>'
             '<path d="M9 14.5a3 3 0 0 0 3 3"/>',
    'theme_river': '<path d="M3 7c3-2.4 6-2.4 9 0s6 2.4 9 0M3 12.5c3-2.4 6-2.4 9 0s6 2.4 9 0'
             'M3 18c3-2.4 6-2.4 9 0s6 2.4 9 0"/>',
    'theme_flood': '<path d="M5.5 12V9L12 3.5 18.5 9v3M3 16c3-2.4 6-2.4 9 0s6 2.4 9 0'
             'M3 20.5c3-2.4 6-2.4 9 0s6 2.4 9 0"/>',
    'theme_tree': '<circle cx="12" cy="9" r="6"/><path d="M12 21.5V9M12 14l2.8-2.8M8.5 21.5h7"/>',
    'theme_forest': '<path d="M8 3L3.5 10H6l-3.5 7h11L10 10h2.5zM8 17v4M14.5 6L16 3.5 20.5 10H18l3.5 7h-4.5M17 17v4"/>',
    'theme_leaf': '<path d="M6 18C3 10 9 4 20.5 3.5 21 15 14 21 6 18zM3 21L14 10"/>',
    'theme_crop': '<path d="M12 21.5V9M12 9c-2.2-1.8-2.2-4.5 0-6.5 2.2 2 2.2 4.7 0 6.5z'
             'M12 14.5c-3.5 0-5.5-1.8-5.5-5 3.5 0 5.5 1.8 5.5 5z'
             'M12 14.5c3.5 0 5.5-1.8 5.5-5-3.5 0-5.5 1.8-5.5 5zM12 20c-3.5 0-5.5-1.8-5.5-5 3.5 0 5.5 1.8 5.5 5z'
             'M12 20c3.5 0 5.5-1.8 5.5-5-3.5 0-5.5 1.8-5.5 5z"/>',
    'theme_soil': '<path d="M3 4h18v16H3zM3 9.5c3-2.4 6-2.4 9 0s6 2.4 9 0M3 15c3-2.4 6-2.4 9 0s6 2.4 9 0"/>',
    'theme_road': '<path d="M8 3L4 21M16 3l4 18M12 4v2.5M12 10.5v3M12 17.5V20"/>',
    'theme_route': '<circle cx="5.5" cy="18" r="2.5"/><circle cx="18.5" cy="6" r="2.5"/>'
             '<path d="M8 18h7.5a3 3 0 0 0 0-6h-7a3 3 0 0 1 0-6H16"/>',
    'theme_bus': '<path d="M4.5 17H2.5V6H19l2.5 5.5V17h-2M9 17h6M2.5 11.5h19M8.5 6v5.5M14.5 6v5.5"/>'
             '<circle cx="6.8" cy="17.5" r="2"/><circle cx="17.2" cy="17.5" r="2"/>',
    'theme_train': '<path d="M6 9a6 6 0 0 1 12 0v8H6zM6 11h12M9 14h.01M15 14h.01M8.5 17L6 21.5M15.5 17l2.5 4.5'
             'M7.5 19.5h9"/>',
    'theme_bike': '<circle cx="5.8" cy="16" r="3.8"/><circle cx="18.2" cy="16" r="3.8"/>'
             '<path d="M5.8 16L9.5 9h6L12 16zM15.5 9l2.7 7M9.5 9L8.7 6.5M7 6.5h3.5M15.5 9l-.8-3H17"/>',
    'theme_walk': '<circle cx="13" cy="4.3" r="1.9"/>'
             '<path d="M12.5 9l-2.5 5.5 4 2.5 1 4.5M10 14.5L9 18l-3 3.5M12.5 9l2.5 3.5 3.5 1'
             'M12.5 9L8 10.5 7 14"/>',
    'theme_truck': '<path d="M4.8 17H2V6h12v11H9.2M14 9.5h4l4 4V17h-1.8M14 17h1.8"/><circle cx="7" cy="17.5" r="2.2"/>'
             '<circle cx="18" cy="17.5" r="2.2"/>',
    'theme_parking': '<rect x="3.5" y="3.5" width="17" height="17" rx="3"/><path d="M9.5 17V7.5h3.5a3 3 0 0 1 0 6H9.5"/>',
    'theme_power': '<path d="M10 3h4l4 18M10 3L6 21M4.5 8h15M4.5 8v2.5M19.5 8v2.5M8 12.5l9 5M16 12.5l-9 5"/>',
    'theme_tap': '<path d="M3 8.5h10a5 5 0 0 1 5 5V15h-4v-1.5H3zM8.5 8.5V4M5.5 4h6M16 18.5V21"/>',
    'theme_pipe': '<path d="M6.5 6.5H12a6 6 0 0 1 6 6V18M6.5 12.5H12V18"/>'
             '<rect x="3" y="4.5" width="3.5" height="10"/><rect x="10" y="18" width="10" height="3.5"/>',
    'theme_antenna': '<circle cx="12" cy="9" r="1.8"/>'
             '<path d="M12 11v10.5M8.5 21.5h7M8 13a5.7 5.7 0 0 1 0-8M16 5a5.7 5.7 0 0 1 0 8'
             'M5 16a10 10 0 0 1 0-14M19 2a10 10 0 0 1 0 14"/>',
    'theme_lamp': '<path d="M5.5 21V7a3.5 3.5 0 0 1 3.5-3.5h3M3 21h5M12 3h7l1.5 4.5h-10zM11.5 11l-2 7M19.5 11l2 7'
             'M15.5 11v7"/>',
    'theme_solar': '<path d="M6 10h12l3 8H3zM4.5 14h15M12 10v11.5M9 21.5h6M12 3v3M6.5 4l1.5 2.5M17.5 4L16 6.5"/>',
    'theme_wind': '<circle cx="12" cy="9.5" r="1.6"/>'
             '<path d="M12 7.9V2M13.4 10.3l5.1 3M10.6 10.3l-5.1 3M12 11.1v10.4M9 21.5h6"/>',
    'theme_waste': '<path d="M9.5 8C5 11 3 21 8 21h8c5 0 3-10-1.5-13zM8.5 8h7'
             'M9.5 8L7.5 3.5l2.8 1.2L12 3l1.7 1.7 2.8-1.2L14.5 8"/>',
    'theme_school': '<path d="M2 9l10-5 10 5-10 5zM6 11v5.5c3.5 3 8.5 3 12 0V11M22 9v6"/>',
    'theme_health': '<path d="M9 3h6v6h6v6h-6v6H9v-6H3V9h6z"/>',
    'theme_shop': '<path d="M3.5 9L5.5 4h13l2 5zM3.5 9a2.8 2.8 0 0 0 5.6 0 2.9 2.9 0 0 0 5.8 0 2.8 2.8 0 0 0 5.6 0'
             'M5.5 13.5V20.5h13v-7M10 20.5V16h4v4.5"/>',
    'theme_industry': '<path d="M3 21V10l6 4v-4l6 4V3h4l1.5 18zM7 17.5h2M13 17.5h2"/>',
    'theme_heritage': '<path d="M3 9l9-6 9 6zM6.5 9v9M12 9v9M17.5 9v9M4.5 18h15M3 21h18"/>',
    'theme_sport': '<path d="M3 5h18v14H3zM12 5v14M3 9.5h3v5H3M21 9.5h-3v5h3"/><circle cx="12" cy="12" r="2.5"/>',
    'theme_food': '<path d="M7 3v18M3.8 3v5a3.2 3.2 0 0 0 6.4 0V3M17.5 14V3c-3 1.5-4.5 5-4.5 11zM17.5 14v7"/>',
    'theme_tent': '<path d="M12 5L2.5 20h19zM10 2.5L12 5l2-2.5M12 11.5L8 20M12 11.5l4 8.5"/>',
    'theme_calendar': '<rect x="3" y="5" width="18" height="16" rx="2"/>'
             '<path d="M3 10h18M8 2.5V7M16 2.5V7M7 13.8h2.5M14.5 13.8H17M7 17.3h2.5"/>',
    'theme_survey': '<path d="M9 4.5H5V21h14V4.5h-4M9 2.5h6v4H9zM8.5 12.5l2 2 4.5-4.5M8.5 17.8h7"/>',
    'theme_photo': '<path d="M3 7.5h4L9 4.5h6l2 3h4V20H3z"/><circle cx="12" cy="13.5" r="3.5"/>',
    'theme_flag': '<path d="M5 21.5V4c4.5-2.5 9 2.5 14.5 0v9.5C14 16 9.5 11 5 13.5"/>',
    'theme_tag': '<path d="M3 3h8.5L21 12.5 12.5 21 3 11.5z"/><circle cx="7.5" cy="7.5" r="1.5"/>',
    'theme_people': '<circle cx="9" cy="8" r="3.5"/>'
             '<path d="M2.5 20c0-4 2.8-6.5 6.5-6.5s6.5 2.5 6.5 6.5M15.5 4.8a3.5 3.5 0 0 1 0 6.4'
             'M18 14.2c2.2 1 3.5 3 3.5 5.8"/>',
    'theme_warning': '<path d="M12 3.5l9.5 17h-19zM12 10v4.5M12 17.5h.01"/>',
    'theme_fire': '<path d="M12.5 2.5c.5 4.5 6 6.5 6 12a6.5 6.5 0 0 1-13 0c0-2.5 1.2-4.3 2.7-5.5.2 1.8.8 2.7 1.9 3 '
             '-.4-3.5.4-7 2.4-9.5z"/>',
}

# PNG files of the plugin replaced by a mockup icon. Files not listed keep their artwork.
PNG_TO_ICON: Dict[str, str] = {
    'layout_edit.svg': 'edit', 'layout_grip.svg': 'grip',
    'layout_up.svg': 'up', 'layout_down.svg': 'down', 'layout_done.svg': 'done',
    'layout_remove.svg': 'trash', 'layout_tools.svg': 'settings',
    'row_unfold.svg': 'group_expand', 'row_fold.svg': 'group_collapse',
    'widget_range.svg': 'widget_range', 'widget_values.svg': 'widget_values',
    'chart_bars.svg': 'chart_bars', 'chart_columns.svg': 'chart_columns',
    'chart_histogram.svg': 'chart_histogram', 'chart_pie.svg': 'chart_pie',
    'identify.png': 'identify', 'identify_alt.png': 'identify',
    'zoom.png': 'zoom',
    'select_black.png': 'select', 'selection_white.png': 'select',
    'track.png': 'track',
    'link.png': 'link',
    'reset_properties.png': 'reset_props',
    'auto_layer_black.png': 'source_layer', 'auto_layer_white.png': 'source_layer',
    'layers.png': 'layers',
    'add_multi.png': 'combine',
    'geo_predicates.png': 'predicates',
    'buffer_value.png': 'buffer',
    'buffer_type.png': 'buffer_type',
    'filter.png': 'filter', 'filter_multi.png': 'filter',
    'undo.png': 'undo',
    'redo.png': 'redo',
    'unfilter.png': 'unfilter',
    'export.png': 'export', 'save.png': 'export',
    'reset.png': 'reset_all',
    'parameters.png': 'settings',
    'projection_black.png': 'projection', 'projection_white.png': 'projection',
    'styles_black.png': 'styles', 'styles_white.png': 'styles',
    'datatype.png': 'datatype',
    'folder_black.png': 'folder', 'folder_white.png': 'folder',
    'zip.png': 'zip',
    'centroid.png': 'centroid',
    # The grid of icons of a panel: what was still drawn from an old PNG, and the drawings it offers by theme
    'add.png': 'add', 'history.png': 'history', 'layer.png': 'theme_pin', 'save_properties.png': 'save',
    'map_black.png': 'map', 'map_white.png': 'map', 'pointing_black.png': 'pick', 'pointing_white.png': 'pick',
    'zoom_alt1.png': 'zoom_choice',
    **{name + '.svg': name for name in ('layer_polygon', 'layer_line', 'layer_point', 'layer_raster', 'layer_cloud',
                                        'layer_table', 'view_3d', 'star', 'preview')},
    **{name + '.svg': name for name in ICON_BODIES if name.startswith('theme_')},
}

# Icons drawn in the danger color instead of the text color.
DANGER_ICONS = frozenset({'reset_all'})


FONT_FILES = ('IBMPlexSans-Regular.ttf', 'IBMPlexSans-SemiBold.ttf', 'IBMPlexMono-Regular.ttf')
_FONTS_REGISTERED: Dict[str, bool] = {}
_FONTS_APP_PROPERTY = 'filtermate_plex_fonts'


def register_fonts() -> bool:
    """Add the bundled IBM Plex fonts (SIL OFL 1.1) to the application, once.

    Returns True when IBM Plex Sans is available; the stylesheet names it
    first and falls back to the system font otherwise.
    """
    if 'done' in _FONTS_REGISTERED:
        return _FONTS_REGISTERED['done']
    ok = False
    try:
        from qgis.PyQt.QtCore import QCoreApplication
        app = QCoreApplication.instance()
        # Plugin reloads re-import this module: the application keeps the answer, so the
        # fonts are added once per QGIS session (they are then visible to the whole session).
        if app is not None and app.property(_FONTS_APP_PROPERTY) is not None:
            _FONTS_REGISTERED['done'] = bool(app.property(_FONTS_APP_PROPERTY))
            return _FONTS_REGISTERED['done']
    except Exception:
        app = None
    try:
        import os
        from qgis.PyQt.QtGui import QFontDatabase
        folder = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), 'resources', 'fonts')
        from qgis.PyQt.QtCore import QByteArray
        for name in FONT_FILES:
            path = os.path.join(folder, name)
            if not os.path.exists(path):
                continue
            # From the bytes: Qt 5 on Windows does not load a font from a network path
            # (plugin folder under \\wsl.localhost or a shared drive), Qt 6 does.
            with open(path, 'rb') as handle:
                font_id = QFontDatabase.addApplicationFontFromData(QByteArray(handle.read()))
            if font_id >= 0 and 'Sans' in name:
                ok = True
    except Exception as exc:  # pragma: no cover - depends on the Qt build
        logger.debug(f"IBM Plex fonts not registered: {exc}")
    _FONTS_REGISTERED['done'] = ok
    if app is not None:
        app.setProperty(_FONTS_APP_PROPERTY, ok)
    return ok


# Shared EXPLORING buttons whose icon changes with the layer kind (mockup rails);
# a button not listed keeps its vector icon.
KIND_BUTTON_ICONS: Dict[str, Dict[str, str]] = {
    'raster': {
        'pushButton_checkable_exploring_selecting': 'preview',  # Identify is hidden on a raster (2026-10-18)
    },
    'point_cloud': {
        'pushButton_exploring_identify': 'class_pipette',  # 2026-10-18: Identify is the class pipette
        'pushButton_checkable_exploring_selecting': 'live_preview',
    },
}


def tokens(dark: bool) -> Dict[str, str]:
    """Color tokens of the dark (mockup) or light variant."""
    return dict(TOKENS['dark' if dark else 'light'])


def apply_tokens(stylesheet: str, dark: bool) -> str:
    """Replace every ``{fm_*}`` placeholder of ``stylesheet``."""
    for key, value in tokens(dark).items():
        stylesheet = stylesheet.replace('{' + key + '}', value)
    for kind, color in KIND_COLORS.items():
        stylesheet = stylesheet.replace('{fm_kind_' + kind + '}', color)
    # A group's title band is its top padding plus its 1 px top border.
    stylesheet = stylesheet.replace('{fm_band_padding}', f"{SPACING['fm_band'] - 1}px")
    stylesheet = stylesheet.replace('{fm_band_arrow}', f"{SPACING['fm_band'] - 2}px")
    # Header: 24 px badges one block under the dock title (ui/layout/mockup_layout.py HEADER_HEIGHT).
    stylesheet = stylesheet.replace('{fm_header_height}', f"{HEADER_BADGE_HEIGHT + SPACING['fm_block']}px")
    for key, value in SPACING.items():
        stylesheet = stylesheet.replace('{' + key + '}', f'{value}px')
    return stylesheet


def icon_key_for(filename: str) -> Optional[str]:
    """Mockup icon replacing a plugin PNG (path or file name), None to keep the PNG."""
    if not filename:
        return None
    name = str(filename).replace('\\', '/').rsplit('/', 1)[-1]
    return PNG_TO_ICON.get(name)


def icon_color(key: str, dark: bool) -> str:
    palette = tokens(dark)
    return palette['fm_danger'] if key in DANGER_ICONS else palette['fm_icon']


def stylesheet_is_dark(widget: Any) -> Optional[bool]:
    """Variant of the FilterMate stylesheet applied above ``widget``, None before any is applied.

    Read from the radio glyph the stylesheet names (style_loader picks it with the token variant),
    so it is the theme actually drawn, whatever the managers or the QGIS palette say.
    """
    owner = widget
    while owner is not None:
        try:
            sheet = owner.styleSheet() if hasattr(owner, 'styleSheet') else ''
        except RuntimeError:
            return None
        if sheet:
            if 'radio_dot_dark.svg' in sheet:
                return True
            if 'radio_dot_white.svg' in sheet:
                return False
        owner = owner.parentWidget()
    return None


def plugin_is_dark(widget: Any) -> bool:
    """Plugin theme of the dock holding ``widget``, which may differ from QGIS'.

    The applied stylesheet first, then the icon manager of the dock, then the widget palette.
    """
    applied = stylesheet_is_dark(widget)
    if applied is not None:
        return applied
    owner = widget
    while owner is not None and getattr(owner, '_icon_manager', None) is None:
        owner = owner.parentWidget()
    if owner is not None:
        return bool(getattr(owner._icon_manager, 'is_dark_mode', False))
    return widget.palette().window().color().lightness() < 128


def content_font(dock: Any) -> Any:
    """The font the sections of the dock are written in: the one of what the dock holds, not its own.

    The form gives the dock 12 points, which its stylesheet keeps from its children. A page that took them for itself
    handed them down to its widgets once it had left the dock and come back.
    """
    inside = dock.widget() if callable(getattr(dock, 'widget', None)) else None
    return (inside if inside is not None else dock).font()


# The reasoning effort (5.1.4): a gauge of three quarters of a circle, filled up to the level chosen, with its needle.
# ``effort_auto`` (the default of the model) has a dashed arc and a dashed needle at the middle, apart from every level.
EFFORT_LEVEL_FRACTIONS = {'none': 0.08, 'minimal': 0.08, 'low': 0.25, 'medium': 0.5, 'high': 0.75, 'xhigh': 0.88,
                          'max': 1.0}


def _gauge_point(fraction: float, radius: float) -> tuple:
    """A point of the gauge: 0 is the bottom left, 1 the bottom right, by the top (a 270 degree sweep)."""
    angle = math.radians(225 - 270 * fraction)
    return 12 + radius * math.cos(angle), 13.5 - radius * math.sin(angle)


def _effort_body(fraction: Optional[float]) -> str:
    """The body of an effort icon; ``None``: the default of the model."""
    radius = 8.5
    start, end = _gauge_point(0, radius), _gauge_point(1, radius)
    dash = ' stroke-dasharray="2.4 2.2"' if fraction is None else ''
    arc_style = dash if dash else ' stroke-opacity=".38"'  # a faint track under the level, a dashed arc without one
    body = (f'<path d="M{start[0]:.2f} {start[1]:.2f}A{radius} {radius} 0 1 1 {end[0]:.2f} {end[1]:.2f}"'
            f'{arc_style}/>')
    shown = 0.5 if fraction is None else fraction
    if fraction is not None:
        reach = _gauge_point(fraction, radius)
        large = 1 if 270 * fraction > 180 else 0
        body += (f'<path d="M{start[0]:.2f} {start[1]:.2f}A{radius} {radius} 0 {large} 1 {reach[0]:.2f} {reach[1]:.2f}"'
                 ' stroke-width="3"/>')
    tip = _gauge_point(shown, 5.6)
    body += (f'<path d="M12 13.5L{tip[0]:.2f} {tip[1]:.2f}"{dash} stroke-width="1.8"/>'
             '<circle cx="12" cy="13.5" r="1.7" fill="currentColor" stroke="none"/>')
    return body


for _level, _fraction in EFFORT_LEVEL_FRACTIONS.items():
    ICON_BODIES['effort_' + _level] = _effort_body(_fraction)
ICON_BODIES['effort_auto'] = _effort_body(None)


def effort_icon_key(level: str) -> str:
    """The icon of a reasoning effort level; the empty level (the default of the model) has its own."""
    return 'effort_' + level if level in EFFORT_LEVEL_FRACTIONS else 'effort_auto'


def svg_document(key: str, color: str) -> str:
    """Standalone SVG of a mockup icon in ``color``."""
    body = ICON_BODIES[key].replace('currentColor', color)
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" '
            f'stroke="{color}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">{body}</svg>')


AGENT_ACTIVITY_STYLES = {
    # orbit seconds, pulse seconds, moving points, point radius (on the 24-unit grid)
    'thinking': (5.4, 2.4, 3, 1.8),
    'reading': (3.6, 1.9, 3, 2.0),
    'working': (2.1, 1.2, 3, 2.1),
    'fetching': (2.8, 1.6, 3, 2.0),
    'responding': (4.2, 2.0, 3, 1.9),
    'waiting': (0, 3.8, 0, 0),
    'retry': (6.4, 3.0, 3, 1.8),
    'stopping': (0, 2.6, 0, 0),
    'idle': (0, 0, 0, 0),
    'complete': (0, 0, 0, 0),
    'drafting': (0, 0, 0, 0),
    'queued': (0, 0, 0, 0),
    'error': (0, 0, 0, 0),
    'searching': (3.0, 1.6, 3, 1.9),
    'processing': (1.6, 1.1, 3, 2.1),
    'editing': (3.2, 1.7, 3, 2.0),
    'exporting': (2.6, 1.5, 3, 2.0),
    'designing': (4.5, 2.0, 3, 1.9),
    'navigating': (2.4, 1.8, 3, 2.0),
    'confirming': (0, 3.8, 0, 0),
    'listening': (0, 1.2, 0, 0),
    'transcribing': (2.9, 1.6, 3, 1.8),
}

STATIC_AGENT_PHASES = frozenset({'idle', 'complete', 'drafting', 'queued', 'error'})

# Simple center marks remain legible in the 32 px activity indicator. Color is never the only state cue.
_AGENT_PHASE_MARKS = {
    'complete': ('#248c68', '<path d="m10.4 12 1.1 1.2 2.2-2.5"/>'),
    'error': ('#c54a56', '<path d="M12 10.2v2.2m0 1v.1"/>'),
    'drafting': ('#3884d4', '<path d="m10.4 12.7-.3 1.1 1.1-.3 2.5-2.5-.8-.8z"/>'),
    'editing': ('#ba7b1e', '<path d="m10.4 12.7-.3 1.1 1.1-.3 2.5-2.5-.8-.8z"/>'),
    'queued': ('#ba7b1e', '<path d="M10.3 10.8h3.4m-3.4 1.2h2.6m-2.6 1.2H12"/>'),
    'reading': ('#3884d4', '<path d="M12 10.7v2.6m0-2.6-1.7-.3v2.6l1.7.3 1.7-.3v-2.6z"/>'),
    'searching': ('#3884d4', '<circle cx="11.6" cy="11.6" r="1.2"/><path d="m12.5 12.5 1.3 1.3"/>'),
    'processing': ('#248c68', '<path d="M10.5 11.7v1.6M12 10.5v2.8m1.5-2v2"/>'),
    'exporting': ('#248c68', '<path d="M12 13.5v-3m-1.2 1.2 1.2-1.2 1.2 1.2m-2.7 1.9v.6h3v-.6"/>'),
    'designing': ('#8656bc', '<path d="m12 10.2.5 1.3 1.3.5-1.3.5-.5 1.3-.5-1.3-1.3-.5 1.3-.5z"/>'),
    'navigating': ('#248c68', '<circle cx="12" cy="12" r="1.1"/><path d="M12 9.8v.8m0 2.8v.8m-2.2-2.2h.8m2.8 0h.8"/>'),
    'waiting': ('#ba7b1e', '<path d="M11 10.5v3m2-3v3"/>'),
    'confirming': ('#ba7b1e', '<path d="M10.9 11a1.1 1.1 0 0 1 2.2 0c0 .8-1.1.7-1.1 1.6m0 .9v.1"/>'),
    'retry': ('#ba7b1e', '<path d="M13.4 11.5a1.5 1.5 0 1 0-.2 1.5m.2-2.5v1.2h-1.2"/>'),
    'stopping': ('#ba7b1e', '<rect x="10.8" y="10.8" width="2.4" height="2.4" rx=".2"/>'),
    'listening': ('#3884d4', '<rect x="11.4" y="10" width="1.2" height="2.5" rx=".6"/><path d="M10.5 11.8a1.5 1.5 0 0 0 3 0M12 13.3v.8"/>'),
    'transcribing': ('#8656bc', '<path d="M10.3 10.5h3.4M12 10.5v3m-1 .1h2"/>'),
}


# The speed of the network mark follows the reasoning effort chosen (5.1.4): the lowest level of the model turns at 0.6
# of the usual pace, the highest at 1.8, evenly in between (a geometric ladder, so each step looks as big as the one
# before); the default of the model, and a model without an effort, keep 1.0.
EFFORT_SPEED_SLOWEST, EFFORT_SPEED_FASTEST = 0.6, 1.8


def effort_speed(levels, level: str) -> float:
    """The speed factor of the activity mark for ``level`` among the ``levels`` of the model (lowest first)."""
    levels = tuple(levels)
    if not level or level not in levels or len(levels) < 2:
        return 1.0
    fraction = levels.index(level) / (len(levels) - 1)
    return round(EFFORT_SPEED_SLOWEST * (EFFORT_SPEED_FASTEST / EFFORT_SPEED_SLOWEST) ** fraction, 3)


AGENT_ORBIT_RADIUS = 6.6  # the moving points turn around the center (12, 12) of the 24-unit grid at this distance
AGENT_ORBIT_SLOTS = ((0.0, '#3884d4'), (120.0, '#d95d65'), (-120.0, '#ba7b1e'))  # start angle (degrees), color
AGENT_PULSE_RADIUS, AGENT_PULSE_SCALES = 4.8, (0.7, 1.15)  # the ring breathes between these two scales


def agent_activity_motion(phase: str, speed: float = 1.0) -> dict:
    """What a phase moves, for a painter that keeps the motion running across phases (the widget of the mark).

    ``spin``: degrees per second, signed (negative turns back); ``pulse``: breaths per second; ``points``: the
    color of each orbit slot, None for a slot without a point; ``radius``: of a point; ``accent``: of the ring.
    """
    phase = phase if phase in AGENT_ACTIVITY_STYLES else 'thinking'
    orbit, duration, count, radius = AGENT_ACTIVITY_STYLES[phase]
    speed = speed if speed and speed > 0 else 1.0
    direction = -1.0 if phase in ('searching', 'transcribing') else 1.0
    colors = ['#ba7b1e'] * len(AGENT_ORBIT_SLOTS) if phase == 'retry' else [color for _angle, color in AGENT_ORBIT_SLOTS]
    return {
        'spin': direction * 360.0 * speed / orbit if orbit else 0.0,
        'pulse': speed / duration if duration else 0.0,
        'points': tuple(colors[index] if index < count and index < len(colors) else None
                        for index in range(len(AGENT_ORBIT_SLOTS))),
        'radius': radius,
        'accent': _AGENT_PHASE_MARKS.get(phase, (None, ''))[0],
    }


def agent_activity_svg(color: str, animated: bool = False, phase: str = 'thinking', hovered: bool = False,
                       speed: float = 1.0, orbit_points: bool = True, center: bool = True) -> str:
    """Network mark with Qt 5/6 compatible pulse and orbit animations.

    The supplied artwork uses animate/animateMotion, which QtSvg ignores. animateTransform works in both
    supported Qt versions. Keep this renderer out of the QIcon cache: it belongs to one visible activity widget.
    Hover enlarges the central disk and its phase mark together, around their shared center. ``speed`` shortens
    (above 1) or lengthens (below 1) the two durations: the renderer repaints at the same pace, only the step changes.
    ``orbit_points`` False leaves out the moving points, ``center`` False the center disk and its phase mark: for a
    painter that draws them itself (the widget of the mark, ``agent_activity_center_svg`` for the center).
    """
    phase = phase if phase in AGENT_ACTIVITY_STYLES else 'thinking'
    animated = animated and phase not in STATIC_AGENT_PHASES
    document = svg_document('agent_network', color)
    orbit, duration, count, radius = AGENT_ACTIVITY_STYLES.get(phase, AGENT_ACTIVITY_STYLES['thinking'])
    speed = speed if speed and speed > 0 else 1.0
    orbit, duration = round(orbit / speed, 3), round(duration / speed, 3)
    accent, mark = _AGENT_PHASE_MARKS.get(phase, (color, ''))
    if mark:
        document = document.replace(f'cx="12" cy="12" r="3.1" fill="{color}"',
                                    f'cx="12" cy="12" r="3.1" fill="{accent}"')
    center_transform = ' transform="translate(12 12) scale(1.5 1.5) translate(-12 -12)"' if hovered else ''
    if hovered:
        center = f'<circle cx="12" cy="12" r="3.1" fill="{accent}" stroke="none"/>'
        document = document.replace(center, f'<g{center_transform}>{center}</g>')
    pulse = ''
    if animated:
        pulse = (
            '<g transform="translate(12 12)"><g>'
            # Qt 6 needs both scale components; a single value can load as animated but never change a pixel.
            '<animateTransform attributeName="transform" type="scale" values="0.7 0.7;1.15 1.15;0.7 0.7" '
            f'dur="{duration}s" repeatCount="indefinite"/>'
            f'<circle r="4.8" fill="none" stroke="{accent}" stroke-opacity="0.5" stroke-width="0.7"/>'
            '</g></g>'
        )
    if count and orbit_points:
        pulse += '<g>'
        if animated:
            direction = -360 if phase in ('searching', 'transcribing') else 360
            pulse += ('<animateTransform attributeName="transform" type="rotate" from="0 12 12" '
                      f'to="{direction} 12 12" dur="{orbit}s" repeatCount="indefinite"/>')
        points = ((18.6, 12, '#3884d4'), (8.7, 17.72, '#d95d65'), (8.7, 6.28, '#ba7b1e'))
        if phase == 'retry':  # the three points in amber: a retry, not the usual work
            points = tuple((x, y, '#ba7b1e') for x, y, _fill in points)
        for x, y, fill in points[:count]:
            pulse += f'<circle cx="{x}" cy="{y}" r="{radius}" fill="{fill}" stroke="none"/>'
        pulse += '</g>'
    if not center:
        return document.replace(f'<circle cx="12" cy="12" r="3.1" fill="{accent}" stroke="none"/>', '').replace(
            '</svg>', pulse + '</svg>')
    if mark:
        ink = '#202020' if accent == '#ba7b1e' else '#ffffff'
        pulse += f'<g{center_transform} stroke="{ink}" stroke-width=".7" fill="none">{mark}</g>'
    return document.replace('</svg>', pulse + '</svg>')


def agent_activity_center_svg(color: str, phase: str = 'thinking') -> str:
    """The center disk of the network mark and its phase mark alone, on the same 24-unit grid: what grows under the
    pointer, drawn over ``agent_activity_svg(..., center=False)``."""
    phase = phase if phase in AGENT_ACTIVITY_STYLES else 'thinking'
    accent, mark = _AGENT_PHASE_MARKS.get(phase, (color, ''))
    body = f'<circle cx="12" cy="12" r="3.1" fill="{accent}" stroke="none"/>'
    if mark:
        ink = '#202020' if accent == '#ba7b1e' else '#ffffff'
        body += f'<g stroke="{ink}" stroke-width=".7" fill="none">{mark}</g>'
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" '
            f'stroke-linecap="round" stroke-linejoin="round">{body}</svg>')


_ICON_CACHE: Dict[tuple, object] = {}


def render_icon(key: str, dark: bool, color: Optional[str] = None):
    """QIcon of a mockup icon (cached), None when QtSvg is unavailable."""
    color = color or icon_color(key, dark)
    cache_key = (key, color)
    if cache_key in _ICON_CACHE:
        return _ICON_CACHE[cache_key]
    try:
        from qgis.PyQt.QtCore import QByteArray, Qt
        from qgis.PyQt.QtGui import QIcon, QPainter, QPixmap
        from qgis.PyQt.QtSvg import QSvgRenderer
    except ImportError:
        return None
    renderer = QSvgRenderer(QByteArray(svg_document(key, color).encode('utf-8')))
    icon = QIcon()
    for size in (16, 24, 32, 48, 64):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()
        icon.addPixmap(pixmap)
    _ICON_CACHE[cache_key] = icon
    return icon


def clear_icon_cache() -> None:
    _ICON_CACHE.clear()


def badge_stylesheet(object_name: str, background: str, text: str = BADGE_TEXT) -> str:
    """Rectangular badge of the mockup (kind / backend)."""
    return (f"QLabel#{object_name}{{color:{text};background-color:{background};font-size:8pt;font-weight:600;"
            f"padding:3px 10px;border-radius:4px;border:none;}}"
            f"QLabel#{object_name}:hover{{background-color:{background};}}")


TITLE_BADGE_RADIUS = 4
TITLE_BADGE_TEXT = '#555555'
TITLE_BADGE_PRESSED = '#c8c8c8'


def title_badge_colors(dark: bool) -> tuple:
    """``(background, hover)`` of the grey badges of the title bar: favorites without any, float, close."""
    return ('#e8e8e8' if dark else '#dcdcdc'), '#ffffff'


def favorites_badge_stylesheet(object_name: str, count: int, dark: bool) -> str:
    """Light square star button of the mockup; amber once favorites exist."""
    background, hover = title_badge_colors(dark)
    if count > 0:
        background, hover = '#f0b35a', '#f5c47a'
    return (f"QLabel#{object_name}{{color:{TITLE_BADGE_TEXT};background-color:{background};font-size:9pt;"
            f"font-weight:600;padding:3px 8px;border-radius:{TITLE_BADGE_RADIUS}px;border:none;}}"
            f"QLabel#{object_name}:hover{{background-color:{hover};}}")


def vector_badge_text(backend_text: str, vector_label: str = 'Vector') -> str:
    """``"Vector · Spatialite"``; the bare text for transient states (``...``, ``⟳``, ``!``).

    ``vector_label`` is translated by the caller (a literal ``tr("Vector")`` there, so
    pylupdate files it under the caller's context).
    """
    text = (backend_text or '').strip()
    if not text or not any(char.isalpha() for char in text):
        return text
    return f"{vector_label} · {text}"


def is_dark_color(hex_color: str) -> bool:
    """Whether a ``#rrggbb`` color is dark (perceived luminance below 128)."""
    try:
        value = hex_color.lstrip('#')
        red, green, blue = int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)
    except (ValueError, IndexError, AttributeError):
        return False
    return 0.299 * red + 0.587 * green + 0.114 * blue < 128
