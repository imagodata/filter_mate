# -*- coding: utf-8 -*-
"""The rule of a raster selection made of objects, the same for the REST and the MCP models.

Nothing but Python here: the stdio MCP server runs in the Python of its client, where ``mcp`` is installed and
FastAPI is not.
"""


def check_segments_selection(segments, minimum, maximum, classes, expression, derivative, dock_objects=False) -> None:
    """Segments are polygons and a selection of their own (shared by the REST and MCP models).

    ``dock_objects`` stands for the objects drawn in the dock: the same selection, read in QGIS.

    Raises:
        ValueError: For a segment that is no polygon WKT, or objects mixed with a pixel selection or given twice.
    """
    for item in segments:
        if not item.strip().upper().startswith(("POLYGON", "MULTIPOLYGON")):
            raise ValueError(f"a segment must be a POLYGON or MULTIPOLYGON WKT, got {item.strip()[:30]!r}")
    if dock_objects and segments:
        raise ValueError("give either segments or dock_objects, not both")
    if minimum is not None or maximum is not None or classes or (expression or "").strip() or derivative != "value":
        what = "dock_objects" if dock_objects else "segments"
        raise ValueError(f"{what} are a selection of their own: leave the range, classes, expression and derivative unset")
