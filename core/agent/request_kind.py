# -*- coding: utf-8 -*-
"""What a request of the user was about, for the usage of a FilterMate Cloud account: one kind of a closed list.

Decided on 25/12/2026: the service keeps, for each request, an identifier and a kind, never its words. The kind comes
from what the agent did, not from what the user wrote, so it is the same in every language: the tools that answered
without an error each have a kind, and the request takes the first of ``KINDS`` among them. It only moves up as the
request goes on, so its last call to the model carries the kind of the whole. The service holds the reference list, in
the same order (filtermate_cloud/kinds.py) and reads a kind it does not know as ``other``.
"""
from __future__ import annotations

OUTPUT, PANEL, PROCESSING, DATA, FILTER = "output", "panel", "processing", "data", "filter"
STYLE, SETTINGS, ANALYSIS, QUESTION = "style", "settings", "analysis", "question"
SUGGESTIONS, DICTATION, OTHER = "suggestions", "dictation", "other"
# In the order that decides: « add the buildings », styled on the way, is data added.
KINDS = (OUTPUT, PANEL, PROCESSING, DATA, FILTER, STYLE, SETTINGS, ANALYSIS, QUESTION, SUGGESTIONS, DICTATION, OTHER)

_BY_KIND = {
    OUTPUT: ("add_chart_to_layout", "contact_sheet", "create_layout", "edit_layout", "export_chart", "export_infographic",
             "export_layers", "export_layout", "filter_and_export_zip", "open_layout", "preview_atlas", "set_atlas",
             "set_export_options"),
    PANEL: ("create_module", "create_widget", "propose_panels", "remove_module", "remove_widget", "run_chart_code",
            "set_module", "set_widget", "show_chart", "show_infographic", "split_module"),
    PROCESSING: ("add_features", "add_field", "contour_lines", "delete_features", "detect_objects", "duplicate_layer",
                 "join_layers", "make_cartogram", "open_model", "propose_processing", "propose_processing_chain",
                 "propose_processing_extension", "propose_processing_map", "propose_service_area", "relations",
                 "run_algorithm", "run_pyqgis", "run_recipe", "segment_objects", "set_form", "show_code",
                 "similar_objects", "update_features"),
    DATA: ("add_basemap", "add_database_table", "add_elevation", "add_layer", "add_osm_features", "add_population",
           "add_service_layer", "bathymetry_sources", "check_dataset_file", "local_copy", "remove_layers",
           "search_data_sources", "search_datasets", "search_imagery", "search_open_data"),
    FILTER: ("apply_favorite", "apply_filter", "clear_filters", "cross_filter", "geometry_filter", "point_cloud_filter",
             "save_favorite", "select_features", "set_exploring"),
    STYLE: ("apply_style_preset", "design_style", "group_layers", "map_theme", "rename_layer", "set_labels",
            "set_layer_options", "set_layer_style", "set_layers_visibility", "set_project_crs"),
    SETTINGS: ("add_project_note", "agent_options", "apply_settings_profile", "change_settings", "control_qgis",
               "describe_settings", "diagnose_performance", "export_settings_profile", "get_setting",
               "remove_project_note", "remove_recipe", "save_recipe", "show_settings_link", "turn_off_agent_options",
               "turn_on_agent_options"),
    # They change the view or nothing that lasts; the tools that only read come here by themselves (``tool_kind``).
    ANALYSIS: ("bookmark", "flash_features", "set_active_layer", "show_message", "undo_agent_step", "zoom_to"),
}
TOOL_KINDS = {name: kind for kind, names in _BY_KIND.items() for name in names}
# How the agent works, not what it does: a question answered after one of them is still a question.
NEUTRAL = frozenset({"ask_user", "load_skill", "search_skills", "use_tools"})


def tool_kind(name: str) -> str:
    """The kind a tool that answered gives its request. A tool that only reads, or one of a connector, is an analysis."""
    return QUESTION if name in NEUTRAL else TOOL_KINDS.get(name, ANALYSIS)


def first_kind(kind: str, other: str) -> str:
    """The one of the two that decides."""
    return min(kind, other, key=KINDS.index)
