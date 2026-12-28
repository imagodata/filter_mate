# -*- coding: utf-8 -*-
"""One line per tool, and the index of the tools a conversation may add with use_tools (token diet, lot 1).

Plain Python. A request carries the core of the tools only (core/agent/families.py); the instructions hold this
index, one line per tool the conversation may add: the model adds what a request needs in one use_tools call.
"""
from __future__ import annotations

from typing import Sequence

MAX_SUMMARY = 60
# Every tool of the chat (the worst case): 4,322 on 2026-11-16 (lot 2), 3,100 for the default settings; on 2026-11-22
# the layouts, projections, cartograms, forms, styles and official styles of the agent brought it near 5,000; on
# 2026-11-26 the five visible-automation tools (open_layout, preview_atlas, flash_features, set_active_layer and
# show_message) bring it near 5,300; on 2026-12-01 show_code brings it to 5,532. On 2026-12-13 propose_panels, beside the
# Processing tools of the same week, brings it to 5,651; on 2026-12-14 split_module to 5,689; on 2026-12-23 set_widget
# to 5,721; on 2026-12-26 describe_module to 5,758, show_plan to 5,783 (two words: the fixed part of a request is at
# 22,998 of its 23,000, tests/unit/agent/test_tool_weight.py). On 2026-12-27 propose_skill brings it to 5,816: its line
# is what a request pays for it until its words ask for the tool.
MAX_INDEX = 5850
INDEX_TITLE = "\n\nOne tool more: use_tools. Before saying a thing cannot be done, look here:"

SUMMARIES = {
    # reading the project
    "list_layers": "Layer types, counts, filters",
    "filter_state": "Active filters",
    "list_favorites": "Saved filters",
    "describe_layer": "Fields, bands, point attributes",
    "field_values": "Distinct field values",
    "layer_statistics": "Count, sum, mean, min, max by group",
    "sample_features": "Feature and attribute sample",
    "identify_at": "Features and raster values at a point",
    "map_context": "Extent, scale, CRS, layer, selections",
    'qgis_capabilities': 'QGIS actions and panels',
    'control_qgis': 'QGIS tables, properties, panels, tools, views',
    "view_map": "Map image",
    # filtering
    "preview_filter": "Count filter matches",
    "apply_filter": "Vector expression filter",
    "cross_filter": "Filter by spatial relation",
    "geometry_filter": "Filter by WKT or box",
    "point_cloud_filter": "Class, elevation, intensity, return",
    "clear_filters": "Clear layer filters",
    "apply_favorite": "Apply a saved filter",
    "save_favorite": "Save current filter",
    "export_layers": "Write filtered layers",
    "filter_and_export_zip": "Filter and ZIP",
    "undo_agent_step": "Undo last agent request",
    # the map and the layer tree
    "zoom_to": "Zoom to layer, selection or extent",
    "select_features": "Select by expression",
    "set_layers_visibility": "Show or hide layers",
    "group_layers": "Group or move layers",
    "rename_layer": "Rename layer/group",
    "bookmark": "Spatial bookmarks: list, save, go to, remove",
    "map_theme": "Map themes: list, save, apply, remove",
    "set_project_crs": "Set the project CRS",
    "find_place": "Geocode place or address",
    # styles and layouts
    "set_layer_style": "Style: colors, classes, heatmap, sizes, relief",
    "set_labels": "Label features, or remove labels",
    "list_style_presets": "IGN/OSM layer styles",
    "apply_style_preset": "Apply an IGN/OSM style",
    "create_layout": "A print layout",
    "export_layout": "A print layout to PDF or PNG",
    # data and analysis
    "find_algorithms": "Find Processing algorithms",
    "processing_catalogue": "Browse Processing registry",
    "diagnose_processing": "Check providers and dependencies",
    "propose_processing": "Review Processing plan",
    "propose_processing_chain": "Review chain",
    "propose_processing_map": "Review map",
    "propose_service_area": "Review reachable lines",
    "propose_processing_extension": "Review an extension",
    "search_processing_extensions": "Find plugins, scripts, models",
    "processing_history": "Processing run details",
    "open_model": "Processing model editor",
    "describe_algorithm": "Processing parameters",
    "run_algorithm": "Run Processing algorithm",
    "add_field": "Add a computed field",
    "join_layers": "Join layer fields by key",
    "set_form": "Attribute form of a layer",
    "relations": "Parent/child relations",
    "update_features": "Edit attributes in buffer",
    "delete_features": "Delete features (edit buffer)",
    "add_features": "Add WKT features in buffer",
    "duplicate_layer": "Duplicate layer, same data",
    "contour_lines": "Contours from elevation",
    "segment_objects": "SAM: objects at guide features",
    "similar_objects": "SAM: like an example",
    "detect_objects": "Buildings, pools on an orthophoto",
    # layers from elsewhere
    "add_layer": "Open file or URL",
    "remove_layers": "Remove layers",
    "search_open_data": "Check WFS/WMS/WMTS",
    "search_datasets": "Catalogue keywords",
    "check_dataset_file": "Check file on area",
    'search_data_sources': 'Web data sources',
    'search_skills': 'Web GIS skills',
    'search_geospatial_references': 'Publications and software',
    'bathymetry_sources': 'Seabed maps, grids, surveys',
    "add_service_layer": "Add WFS/WMS/WMTS",
    "search_imagery": "Satellite scenes",
    "add_basemap": "Add a web basemap",
    "add_elevation": "Elevation raster by area",
    "add_population": "Population raster by area",
    "add_osm_features": "OSM by tags and area",
    "local_copy": "Copy WFS/WMS",
    "list_database_tables": "List PostgreSQL tables",
    "add_database_table": "Add PostgreSQL layer",
    # FilterMate itself
    "describe_settings": "Find FilterMate settings",
    "get_setting": "Read a setting",
    "change_settings": "Edit FilterMate settings",
    "diagnose_performance": "Diagnose slow operations",
    "export_settings_profile": "Save settings to profile",
    "apply_settings_profile": "Apply settings profile",
    "show_settings_link": "Settings or feedback link",
    "agent_options": "Sources and connectors on/off",
    "turn_off_agent_options": "Disable sources, connectors",
    "turn_on_agent_options": "Enable sources, connectors",
    "layer_options": "EXPLORING and FILTERING options",
    "set_layer_options": "Set EXPLORING and FILTERING options",
    "set_exploring": "EXPLORING layer and tools",
    "export_options": "EXPORTING panel options",
    "set_export_options": "Prepare the EXPORTING panel",
    # the conversation
    "load_skill": "Instructions of a kind of task",
    "use_tools": "Add tools of this index",
    "ask_user": "Ask with clickable choices",
    "add_project_note": "Record a project fact",
    "remove_project_note": "Forget a project note",
    "save_recipe": "Save request actions as recipe",
    "remove_recipe": "Forget a recipe",
    "run_recipe": "Replay recipe after this request",
    "create_widget": "Add widget",
    "create_module": "Create tab",
    "set_module": "Edit tab",
    "remove_module": "Remove tab",
    "propose_panels": "Panels for this project, as a card",
    "show_plan": "Panels plan",
    "propose_skill": "Keep as a skill",
    "split_module": "Split tab into panels",
    "describe_module": "Read tab, what to improve",
    "remove_widget": "Remove a widget",
    "set_widget": "Edit widget",
    "show_chart": "A Python chart in the chat",
    "export_chart": "A chart as PNG, JPG, SVG or PDF",
    "show_infographic": "Infographic of up to four charts",
    "export_infographic": "Offline HTML, image, SVG or PDF",
    "describe_layout": "Read a layout",
    "open_layout": "Open a layout in its designer",
    "preview_atlas": "Turn atlas preview pages",
    "flash_features": "Highlight features in place",
    "set_active_layer": "Activate layer in tree",
    "show_message": "QGIS message bar",
    "set_atlas": "Atlas of a layout",
    "suggest_crs": "Projections suited to the data",
    "design_style": "A style from a validated palette",
    "list_palettes": "Checked palettes by role",
    "make_cartogram": "Areas that show a number",
    "edit_layout": "Change a layout",
    "add_chart_to_layout": "A chart in a layout",
    "run_chart_code": "A chart drawn by your d3 code",
    "run_pyqgis": "Run approved Python in QGIS (expert)",
    "show_code": "A script or a model as a card to install or save",
}


def index_block(available: Sequence, compact: bool = False) -> str:
    """The index of the tools ``available`` (``ToolSpec`` with their ``summary``), in their order; "" without any."""
    if not available:
        return ""
    if compact:
        # The task's preoffer supplies full schemas; other capabilities remain discoverable by exact name.
        return INDEX_TITLE + "\n" + ", ".join(tool.name for tool in available)
    return INDEX_TITLE + "".join(f"\n- {tool.name}: {tool.summary}" for tool in available)
