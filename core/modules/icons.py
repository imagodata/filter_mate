"""The icons a panel or a widget of the project can take, by theme; independent of QGIS and Qt.

File names only (the drawings: ui/styles/mockup_design.py; their words: ui/widgets/icon_grid.py). ``OFFERED`` is what
the grid and the agent propose. ``KEPT`` are the names proposed before: a project saved with one keeps it, so a name
is never taken out of ``ICONS``.
"""
from typing import Dict, Tuple

# Eight by theme: a line of the menu of a panel (ui/controllers/layout_editor.py).
THEMES: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("choose", (
        "filter_multi.png", "select_black.png", "identify.png", "zoom.png", "track.png", "link.png",
        "geo_predicates.png", "buffer_value.png",
    )),
    ("layers", (
        "layers.png", "layer_polygon.svg", "layer_line.svg", "layer_point.svg", "layer_raster.svg", "layer_cloud.svg",
        "layer_table.svg", "view_3d.svg",
    )),
    ("figures", (
        "widget_range.svg", "widget_values.svg", "chart_bars.svg", "chart_columns.svg", "chart_histogram.svg",
        "chart_pie.svg", "history.png", "star.svg",
    )),
    ("map", (
        "map_black.png", "preview.svg", "styles_black.png", "projection_black.png", "export.png", "folder_black.png",
        "datatype.png", "parameters.png",
    )),
    ("territory", (
        "theme_parcel.svg", "theme_boundary.svg", "theme_zoning.svg", "theme_building.svg", "theme_house.svg",
        "theme_pin.svg", "theme_relief.svg", "theme_worksite.svg",
    )),
    ("nature", (
        "theme_water.svg", "theme_river.svg", "theme_flood.svg", "theme_tree.svg", "theme_forest.svg",
        "theme_leaf.svg", "theme_crop.svg", "theme_soil.svg",
    )),
    ("travel", (
        "theme_road.svg", "theme_route.svg", "theme_bus.svg", "theme_train.svg", "theme_bike.svg", "theme_walk.svg",
        "theme_truck.svg", "theme_parking.svg",
    )),
    ("networks", (
        "theme_power.svg", "theme_tap.svg", "theme_pipe.svg", "theme_antenna.svg", "theme_lamp.svg",
        "theme_solar.svg", "theme_wind.svg", "theme_waste.svg",
    )),
    ("places", (
        "theme_school.svg", "theme_health.svg", "theme_shop.svg", "theme_industry.svg", "theme_heritage.svg",
        "theme_sport.svg", "theme_food.svg", "theme_tent.svg",
    )),
    ("follow_up", (
        "theme_calendar.svg", "theme_survey.svg", "theme_photo.svg", "theme_flag.svg", "theme_tag.svg",
        "theme_people.svg", "theme_warning.svg", "theme_fire.svg",
    )),
)
OFFERED: Tuple[str, ...] = tuple(name for _theme, names in THEMES for name in names)
KEPT: Tuple[str, ...] = (
    "add.png", "add_multi.png", "auto_layer_black.png", "auto_layer_white.png", "buffer_type.png", "centroid.png",
    "filter.png", "folder_white.png", "icon.png", "identify_alt.png", "layer.png", "logo.png", "map_white.png",
    "old.png", "pointing_black.png", "pointing_white.png", "projection_white.png", "qfield.png", "redo.png",
    "reset_properties.png", "save.png", "save_properties.png", "selection_white.png", "styles_white.png", "undo.png",
    "unfilter.png", "zip.png", "zoom_alt1.png",
)
# Explicit filenames, never a path supplied by a project or a model.
ICONS: Tuple[str, ...] = tuple(sorted(OFFERED + KEPT))
# A kept name whose drawing is one of the grid: the cell that shows it.
SAME_DRAWING: Dict[str, str] = {
    "filter.png": "filter_multi.png", "folder_white.png": "folder_black.png", "identify_alt.png": "identify.png",
    "layer.png": "theme_pin.svg", "map_white.png": "map_black.png", "projection_white.png": "projection_black.png",
    "save.png": "export.png", "selection_white.png": "select_black.png", "styles_white.png": "styles_black.png",
    "zoom_alt1.png": "zoom.png",
}


def _word(name: str) -> str:
    stem = name.rsplit(".", 1)[0]
    return (stem[len("theme_"):] if stem.startswith("theme_") else stem).replace("_black", "")


# What the agent calls each icon offered (``parcel``, ``map``): the list goes twice with the tools of the panels
# (core/agent/tool_catalog.py), so it is kept short, and a word says more than the name of a file.
WORDS: Dict[str, str] = {_word(name): name for name in OFFERED}


def file_name(word: str) -> str:
    """The file of an icon the agent names by its word; a file name, or anything else, as it is."""
    return WORDS.get(word, word)


def shown_name(name: str) -> str:
    """The name the grid shows for ``name``: itself, or the one offered with the same drawing."""
    return SAME_DRAWING.get(name, name)
