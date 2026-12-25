"""What an accessor answers: the layers, the filters in place and the result of each operation."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class LayerSummary:
    """Lightweight projection of a QGIS layer for API consumers.

    Mirrors the subset of LayerInfo that REST clients care about — kept
    intentionally small so the response payload stays predictable across
    schema migrations.
    """
    layer_id: str
    name: str
    provider_type: str
    feature_count: int = -1
    geometry_type: str = ""
    crs_authid: str = ""
    has_active_filter: bool = False
    active_filter_expression: str = ""
    # FilterMate 5: "vector", "raster" or "point_cloud" (vector by default so
    # older clients and accessors keep working).
    layer_kind: str = "vector"
    # Checked in the layer tree, with every group above it. The rows come in the order of the tree, top first.
    visible: bool = True
    # The groups it sits in, outermost first, joined by " / "; empty at the root.
    group: str = ""
    # What the agent did to a layer it added: where it was put in the tree and the style it started with; empty
    # for a layer listed, or kept as it came (core/agent/map_coherence.py).
    arranged: str = ""


@dataclass(frozen=True)
class AddedCatalogueLayer(LayerSummary):
    """An added layer and the source evidence observed for a catalogue replacement, when requested."""
    replacement_source: Optional[Dict[str, Any]] = None


@dataclass(frozen=True)
class AddedServiceLayer(LayerSummary):
    """A layer of a web service just added, with what the caller should know of it (a BD TOPO layer of the
    Géoplateforme drawn only closer than a scale); a field of its own, not of every summary the lists give.

    ``existing`` True: the project already held a layer of that service and name; it is the one answered, nothing was
    added (a model that asks again for the same layer must not pile up copies of it).

    ``mode`` is what a WFS layer became over its ``area``: ``copy`` (few features: a layer of the temporary files),
    ``stream`` (many: on its service, cut to the area) or ``unknown`` (not counted: on its service, cut to the area);
    ``complete`` False for a copy that is not.
    ``requested_bbox`` is the requested WFS area in longitude and latitude.
    ``existing_extent_relation`` compares that area with the current copy or spatial filter on a reused layer.
    ``filter`` is the filter the server applies to it, when one was asked at the add."""
    note: str = ""
    existing: bool = False
    mode: str = ""
    area: str = ""
    complete: Optional[bool] = None
    filter: str = ""
    vector_observation: Dict[str, Any] = field(default_factory=dict)
    requested_bbox: List[float] = field(default_factory=list)
    existing_extent_relation: str = ""
    replacement_source: Optional[Dict[str, Any]] = None


@dataclass(frozen=True)
class CrossFilterResult:
    """Outcome of a cross filter (FilterMate 5): targets of any kind filtered by a source of any kind."""
    filtered: List[str] = field(default_factory=list)
    failed: Dict[str, str] = field(default_factory=dict)
    error: Optional[str] = None
    # Layers left out on purpose (not found, not filterable, the source itself), apart from ``failed``.
    skipped: Dict[str, str] = field(default_factory=dict)
    # Layers filtered with a reservation, also in ``filtered``: a web service read up to its
    # feature or time budget keeps exact features only, some may be missing (partial result).
    warnings: Dict[str, str] = field(default_factory=dict)
    # Features each filtered layer keeps, when it was counted.
    kept: Dict[str, int] = field(default_factory=dict)
    # What each filtered raster or point cloud keeps, in its own unit, never in ``kept`` (features, added up):
    # {"unit": "pixels" | "points", "kept": n or None (not counted), "of": the total or None, "note": how, optional}.
    measures: Dict[str, Dict[str, Any]] = field(default_factory=dict)


@dataclass(frozen=True)
class OperationResult:
    """Outcome of a FilterMate 5 operation on several layers (point clouds, unfilter, export)."""
    done: List[str] = field(default_factory=list)
    failed: Dict[str, str] = field(default_factory=dict)
    skipped: Dict[str, str] = field(default_factory=dict)
    error: Optional[str] = None
    # Export: layer name -> file written (server side); in a zip, the name of the file in it.
    outputs: Dict[str, str] = field(default_factory=dict)
    # Export (2026-11-22): the zip, or else the single GeoPackage; the table of each layer in that GeoPackage; the
    # style file of each layer.
    package: Optional[str] = None
    tables: Dict[str, str] = field(default_factory=dict)
    styles: Dict[str, str] = field(default_factory=dict)
    # Layer name -> what is still true of it once done (a layer cleared of its filters, still cut to its work area).
    notes: Dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class FilteredLayer:
    """A layer FilterMate currently filters: subset string and / or derived (clipped) source."""
    layer_id: str
    name: str
    layer_kind: str
    subset: str = ""
    derived: bool = False


@dataclass(frozen=True)
class HistoryStep:
    """One entry in the undo/redo stack — what an undo/redo response carries.

    Issue #33. Not the full HistoryService entry shape — clients only
    need to know *which* layer is now in *which* state.
    """
    layer_name: str
    expression: str  # "" when the step is "filter cleared"
    is_clear: bool = False


@dataclass(frozen=True)
class Favorite:
    """Stored filter preset surfaced to API consumers (issue #32)."""
    favorite_id: str
    name: str
    description: str = ""
    layer_name: str = ""
    expression: str = ""


@dataclass(frozen=True)
class FilterStatus:
    """Snapshot of the FilterMate session's filter state.

    Issue #31. The current PublicAPI is synchronous (apply returns when
    the filter is materialized) so ``status`` is always ``"idle"`` or
    ``"completed"``. The async ``"pending"`` / ``"running"`` states are
    reserved for the future task-based variant — keeping them in the
    enum stops a contract change when async lands.
    """
    status: str  # "idle" | "completed" | "pending" | "running" | "error"
    active_filters: Dict[str, str] = field(default_factory=dict)
    active_filters_count: int = 0
    last_applied_at: Optional[str] = None  # ISO-8601 UTC, None when idle
    last_applied_layer: Optional[str] = None
    last_applied_source: Optional[str] = None
    last_error: Optional[str] = None


@dataclass(frozen=True)
class LayerDetails:
    """What it takes to write a filter on a layer: its fields, bands or point attributes."""
    layer_id: str
    name: str
    layer_kind: str
    provider_type: str = ""
    crs_authid: str = ""
    geometry_type: str = ""
    feature_count: int = -1
    subset: str = ""
    # Vector: the language its filter is written in: postgresql, sqlite, ogr_sql or qgis_expression.
    sql_dialect: str = ""
    # Vector: {"name", "type", "alias", "filterable"}; virtual and joined fields are not filterable.
    # The agent omits an empty alias and a true filterable (core/agent/field_rows.py).
    fields: List[Dict[str, Any]] = field(default_factory=list)
    # Raster: {"band", "name", "classes": [{"value", "label"}]}, classes only on a paletted band.
    bands: List[Dict[str, Any]] = field(default_factory=list)
    # Raster: size of a pixel, in the units of the layer CRS.
    pixel_size: Optional[float] = None
    # Point cloud: attribute names (Z, Classification, Intensity...).
    attributes: List[str] = field(default_factory=list)
    # Where it sits in the layer tree: checked with its groups, and those groups joined by " / ".
    visible: bool = True
    group: str = ""
    # [xmin, ymin, xmax, ymax] in the layer CRS; empty when unknown, and for a web service (not read to answer).
    extent: List[float] = field(default_factory=list)
    # How it is drawn: {"renderer", "field", "classes", "labels", "opacity", "min_scale", "max_scale"}, each only
    # when it applies. No attribute value is given.
    style: Dict[str, Any] = field(default_factory=dict)
    # Vector: {"layer", "field", "target_field", "prefix"} of each join; joined fields are not filterable.
    joins: List[Dict[str, Any]] = field(default_factory=list)
    # Vector: {"name", "role" (parent or child), "layer", "fields": [{"field", "other_field"}]} of the project.
    relations: List[Dict[str, Any]] = field(default_factory=list)
    # Vector: in editing mode, and holding changes not saved yet.
    editing: bool = False
    unsaved: bool = False
    source_records: List[Dict[str, Any]] = field(default_factory=list)
    rendered_map_copy: bool = False


@dataclass(frozen=True)
class FieldValues:
    """Distinct values of a field, among the features the layer shows now."""
    layer_name: str
    field: str
    values: List[Any] = field(default_factory=list)
    # More values exist than ``values`` holds.
    truncated: bool = False
    minimum: Any = None
    maximum: Any = None
    # A web service layer is read in its area: which area, how many features were read there, and, when the area holds
    # more than the cap of the tools, ``complete`` False with a ``note``. All empty for a layer read as a whole.
    area: str = ""
    features_read: Optional[int] = None
    complete: bool = True
    note: str = ""


@dataclass(frozen=True)
class LayerStatistics:
    """Statistics of a field or of the geometries of a vector layer, in all and by the values of another field."""
    layer_name: str
    # Empty when features are counted or geometries measured. No default: one would hide ``dataclasses.field`` below.
    field: str
    # "length" or "area" when the geometries are measured instead of a field; ``unit`` is then m or m2.
    measure: str = ""
    unit: str = ""
    # The ellipsoid the measure was made on; empty for a planar one.
    ellipsoid: str = ""
    selected_only: bool = False
    # Features read: those the layer shows now, or its selection.
    feature_count: int = 0
    # {"count", "nulls", "minimum", "maximum"} and "sum", "mean", "stdev" for numbers, "distinct" otherwise.
    # Empty when only features are counted.
    statistics: Dict[str, Any] = field(default_factory=dict)
    group_by: str = ""
    # {"value", "feature_count"} and the same statistics, the largest groups first.
    groups: List[Dict[str, Any]] = field(default_factory=list)
    groups_total: int = 0
    # More groups exist than ``groups`` holds.
    truncated: bool = False
    # What the groups are ranked by: "sum" (of the numbers of a field or of a measure), else "feature_count".
    ranked_by: str = ""
    # A web service layer is read in its area: which area (empty for a layer read as a whole).
    area: str = ""


@dataclass(frozen=True)
class FeatureSample:
    """A few features of a vector layer."""
    layer_name: str
    crs_authid: str = ""
    # {"fid", "attributes": {name: value}, "geometry": {"type", "centroid", "bbox"}}, geometry only when asked.
    features: List[Dict[str, Any]] = field(default_factory=list)
    # More features match than ``features`` holds.
    truncated: bool = False
    # The layer has more fields than a row holds.
    fields_truncated: bool = False
    # "the layer", or "the features the map shows" for a web service, never read as a whole.
    scope: str = "the layer"


@dataclass(frozen=True)
class IdentifyResult:
    """What lies at a point of the map."""
    x: float
    y: float
    crs: str = ""
    tolerance: float = 0.0
    # {"layer_name", "layer_kind", "features": [{"fid", "attributes"}], "truncated"} for a vector layer,
    # {"layer_name", "layer_kind", "values": [{"band", "value"}]} for a raster; only the layers with something.
    layers: List[Dict[str, Any]] = field(default_factory=list)
    # Layers left out: web services, and those that could not answer.
    skipped: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class AlgorithmList:
    """Processing algorithms the agent may run, found by words."""
    query: str
    # {"id", "name", "group", "summary", "provider", "provider_name", "is_model", "requires_disk"}
    algorithms: List[Dict[str, Any]] = field(default_factory=list)
    total: int = 0
    note: str = ""


@dataclass(frozen=True)
class AlgorithmDescription:
    """What a Processing algorithm does, its parameters and its outputs."""
    id: str
    name: str = ""
    group: str = ""
    help: str = ""
    # {"name", "type", "description", "optional", and when they apply "default", "options", "multiple", "parent",
    # "minimum", "maximum", "value" (how to give it), "destination" (an output FilterMate writes)}
    parameters: List[Dict[str, Any]] = field(default_factory=list)
    # {"name", "type", "description"}
    outputs: List[Dict[str, Any]] = field(default_factory=list)
    # Parameters that cannot be given (files, folders, connections): they stay unset.
    left_out: List[str] = field(default_factory=list)
    note: str = ""
    provider: str = ""
    provider_name: str = ""
    is_model: bool = False
    requires_disk: bool = False
    storage_note: str = ""
    steps: List[Dict[str, Any]] = field(default_factory=list)
    outside_note: str = ""


@dataclass(frozen=True)
class AlgorithmRun:
    """What a Processing algorithm made: layers added to the project, and the values it answered."""
    algorithm: str
    name: str = ""
    # {"output", "layer_id", "name", "layer_kind", "feature_count"}
    layers: List[Dict[str, Any]] = field(default_factory=list)
    # Outputs the algorithm left empty or did not write.
    not_made: List[str] = field(default_factory=list)
    values: Dict[str, Any] = field(default_factory=dict)
    messages: List[str] = field(default_factory=list)
    # How the run measured, when it measured: {"unit", "ellipsoid", "reprojected": [{"layer", "from", "to", "why"}]}.
    measures: Dict[str, Any] = field(default_factory=dict)
    # A distance that depends on a CRS parameter that is not in metres, said in words.
    warnings: List[str] = field(default_factory=list)
    trace_id: str = ""
    output_discrepancies: List[Dict[str, Any]] = field(default_factory=list)
    enum_selections: Dict[str, List[Dict[str, Any]]] = field(default_factory=dict)


@dataclass(frozen=True)
class StyleResult:
    """How a layer is drawn after a change: never the values of its classes."""
    layer_name: str
    mode: str = ""
    field: str = ""
    classes: int = 0
    ramp: str = ""
    method: str = ""
    # Raster: the band and the range of values stretched over the ramp.
    band: Optional[int] = None
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    opacity: Optional[float] = None
    # How the layer mixes with what is drawn under it, when the call set it.
    blend: str = ""
    # Raster, hillshade: where the light comes from, and how much the heights are stretched.
    azimuth: Optional[float] = None
    altitude: Optional[float] = None
    z_factor: Optional[float] = None
    # What the model must know about the answer (a range left out because the user shares no values).
    note: str = ""
    # dot_density: how much of the field one dot stands for.
    per_dot: Optional[float] = None


@dataclass(frozen=True)
class LabelsResult:
    """The labels of a vector layer after a change."""
    layer_name: str
    labels: bool = False
    field: str = ""
    # The expression written on the map, when the labels are not the values of one field.
    expression: str = ""
    # The labels show when the map is at least this close (1:visible_from_scale); None at every scale.
    visible_from_scale: Optional[float] = None
    # Where the labels go: auto, curved, parallel or horizontal for lines; centroid, horizontal, free, around or
    # perimeter for polygons; around for points.
    placement: str = ""


@dataclass(frozen=True)
class EditResult:
    """An edit of features, in the edit buffer of the layer: nothing is saved until the user saves it."""
    layer_name: str
    changed: int = 0
    deleted: int = 0
    added: int = 0
    editing: bool = True
    unsaved: bool = True
    note: str = ""


@dataclass(frozen=True)
class LayoutResult:
    """A print layout added to the project."""
    name: str
    page: str = ""
    orientation: str = ""
    # map, title, legend, scale_bar, north_arrow: what it holds.
    items: List[str] = field(default_factory=list)
    # given, layer, view or layers: where the extent of its map comes from.
    extent_from: str = ""
    scale: Optional[float] = None
    layers: Any = None
    note: str = ""


@dataclass(frozen=True)
class LayoutExport:
    """A layout written to a file."""
    name: str
    format: str = ""
    dpi: int = 0
    # Relative to the export folder: the paths of this machine are not given out.
    path: str = ""
    bytes: int = 0
    # Files written: one per page of an image or SVG, one per feature of an atlas (then path is its folder).
    files: int = 0
    pages: int = 0
    atlas: bool = False
    # Companion JSON in the same export, when source evidence was recorded.
    sources_file: str = ""
    note: str = ""


@dataclass(frozen=True)
class FieldAdded:
    """A field added to a layer, in its edit buffer."""
    layer_name: str
    field: str
    type: str = "text"
    computed: int = 0
    editing: bool = True
    unsaved: bool = True
    note: str = ""
    formula_error: str = ""


@dataclass(frozen=True)
class JoinAdded:
    """A join of the project: the fields of another layer beside each feature."""
    layer_name: str
    join_layer: str
    fields_added: List[str] = field(default_factory=list)
    note: str = ""


@dataclass(frozen=True)
class LayerTreeChange:
    """Layers put in a group of the layer tree."""
    group: str = ""
    groups_made: List[str] = field(default_factory=list)
    moved: List[str] = field(default_factory=list)
    not_found: List[str] = field(default_factory=list)
    note: str = ""  # what was left out of the call (``position`` with ``above``)


@dataclass(frozen=True)
class LayerRename:
    """A layer under another name."""
    layer_id: str
    name: str
    previous: str = ""


@dataclass(frozen=True)
class Bookmarks:
    """The spatial bookmarks of the project after an action on one of them."""
    action: str
    name: str = ""
    bookmarks: List[str] = field(default_factory=list)
    replaced: bool = False
    extent_wkt: str = ""


@dataclass(frozen=True)
class MapThemes:
    """The map themes of the project after an action on one of them."""
    action: str
    name: str = ""
    themes: List[str] = field(default_factory=list)
    replaced: bool = False
    layers_shown: int = -1


@dataclass(frozen=True)
class ProjectCrs:
    """The CRS of the project after a change."""
    crs: str
    description: str = ""
    units: str = ""
    geographic: bool = False
    previous: str = ""
    note: str = ""


@dataclass(frozen=True)
class FilterPreview:
    """What a filter expression would keep, tried on a private copy of the layer."""
    layer_name: str
    expression: str
    valid: bool
    feature_count: int = -1
    error: str = ""
    # A web service layer is tried in its area: which area (empty otherwise), and, when the area holds more than the
    # cap of the tools, ``complete`` False with a ``note``.
    area: str = ""
    complete: bool = True
    note: str = ""


@dataclass(frozen=True)
class MapContext:
    """What the user is looking at. ``available`` is False without a map canvas (headless QGIS)."""
    available: bool = False
    project_crs: str = ""
    canvas_crs: str = ""
    extent_wkt: str = ""
    scale: Optional[float] = None
    # [xmin, ymin, xmax, ymax] of ``extent_wkt``, in ``canvas_crs``.
    extent: List[float] = field(default_factory=list)
    active_layer_id: str = ""
    active_layer_name: str = ""
    # {"layer_id", "name", "selected_count"} of the vector layers with a selection.
    selections: List[Dict[str, Any]] = field(default_factory=list)
    # Names of the print layouts of the project.
    layouts: List[str] = field(default_factory=list)
    # {"layer_id", "name", "crs_authid", "count", "area_m2", "extent_wkt"} of the rasters with objects drawn
    # in the dock (the SAM targets of the PIPETTE group): what ``dock_objects`` of a raster selection uses.
    drawn_objects: List[Dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class ViewState:
    """Where the map looks after a zoom; ``interrupted``: the user (or QGIS) moved the map before it ended."""
    extent_wkt: str = ""
    scale: Optional[float] = None
    interrupted: bool = False


@dataclass(frozen=True)
class SelectionResult:
    """The selection of a vector layer after a change."""
    layer_id: str
    layer_name: str
    selected_count: int = 0


@dataclass(frozen=True)
class SegmentResult:
    """Objects SAM drew on a raster from guide features, added to the project as a polygon layer."""
    # Summary of the layer added: layer_id, name, layer_kind, provider_type, crs_authid, feature_count.
    layer: Dict[str, Any] = field(default_factory=dict)
    # Guide features given (-1 when not counted: a web service); those with an object; those without.
    guide_features: int = -1
    drawn: int = 0
    without_object: int = 0
    # The time allowed ran out before every feature was tried.
    stopped_early: bool = False
    seconds: float = 0.0
    # {"median", "minimum"} of the score SAM gives its masks.
    sam_score: Optional[Dict[str, Any]] = None
    # Polygon guides: {"median", "minimum", "below_half"} of the overlap of each footprint with its object.
    sam_iou: Optional[Dict[str, Any]] = None


@dataclass(frozen=True)
class SimilarResult:
    """Objects that look like an example, found by SAM on a raster and added to the project as a polygon layer."""
    # Summary of the layer added; None when nothing was found (no layer added).
    layer: Optional[Dict[str, Any]] = None
    objects: int = 0
    # Places drawn by SAM; windows of 1024 pixels searched, and planned for the area.
    examined: int = 0
    windows: int = 0
    windows_planned: int = 0
    # The time allowed ran out before every window was searched.
    stopped_early: bool = False
    seconds: float = 0.0
    # {"count", "sam_score": {"median", "minimum"}, "area_m2": {"minimum", "maximum"}} of the examples as SAM drew them.
    examples: Dict[str, Any] = field(default_factory=dict)
    # {"median", "minimum"} of the appearance (cosine of the features with the example's) of the objects found.
    appearance: Optional[Dict[str, Any]] = None


@dataclass(frozen=True)
class DetectResult:
    """Objects of a class found by FLAIR on an orthophoto and added to the project as a polygon layer."""
    # Summary of the layer added; None when nothing was found (no layer added).
    layer: Optional[Dict[str, Any]] = None
    objects: int = 0
    # {class: {"count", "area_m2"}} of each class asked.
    by_class: Dict[str, Any] = field(default_factory=dict)
    area_km2: float = 0.0
    # Part of the area hidden under a mosaic (a sensitive site), where nothing was looked for.
    hidden_percent: float = 0.0
    failed_tiles: int = 0
    # Drawn in plain blocks everywhere: pixels too large for the model, or a hidden site.
    coarse_image: bool = False
    seconds: float = 0.0


@dataclass(frozen=True)
class OpenDataResult:
    """Open data matches. catalogue_only lists STAC scenes without a compatible raster URL.

    A successful fallback identifies the catalogue that supplied the datasets.
    """
    platform: str
    query: str
    datasets: List[Dict[str, Any]] = field(default_factory=list)
    count: int = 0
    catalogue_only: List[Dict[str, Any]] = field(default_factory=list)
    fallback: Optional[Dict[str, Any]] = None


@dataclass(frozen=True)
class ImagerySearchResult(OpenDataResult):
    """For a scene search, the WGS84 bounds submitted to the catalogue."""

    requested_bbox: Optional[List[float]] = None


@dataclass(frozen=True)
class LocalCopyResult:
    """A web service layer and what it reads now: its service, or its local copy of an area (``reads``).

    ``feature_count`` for a copy of features (WFS), ``resolution`` (map units per pixel) and ``holes`` (requests the
    service did not answer) for a copy of a web map. ``complete`` False: the copy stopped at its most features or
    its longest time, or has holes; ``notes`` say which."""
    layer_id: str
    name: str
    reads: str = "service"
    kind: str = ""
    file: str = ""
    folder: str = ""
    complete: bool = True
    summary: str = ""
    feature_count: Optional[int] = None
    resolution: Optional[float] = None
    holes: Optional[int] = None
    notes: List[str] = field(default_factory=list)
    area: str = ""


@dataclass(frozen=True)
class ElevationResult:
    """The elevation of an area, added to the project as a raster layer written on a grid in metres."""
    layer_id: str
    name: str
    platform: str = ""
    crs_authid: str = ""
    # Size of a pixel, in metres, and of the grid, in pixels.
    resolution: float = 0.0
    width: int = 0
    height: int = 0
    # The heights it holds, in metres: what a ramp is stretched over and contours are drawn between.
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    mean: Optional[float] = None
    size: str = ""
    attribution: str = ""
    note: str = ""
    arranged: str = ""
    requested_bbox: List[float] = field(default_factory=list)  # Work area in EPSG:4326.


@dataclass(frozen=True)
class PopulationResult:
    """The people of an area, added to the project as a raster of people per pixel, on the grid of its source."""
    layer_id: str
    name: str
    platform: str = ""
    crs_authid: str = ""
    # Size of a pixel on the ground ("about 65 x 93 m"), and of the grid, in pixels.
    resolution: str = ""
    width: int = 0
    height: int = 0
    # People of the area asked (summed on the pixels of the source; the layer when the area is too large for that),
    # and in the most crowded pixel of the layer.
    total: int = 0
    maximum: Optional[float] = None
    # What the total covers: its bounds (west, south, east, north), its surface and the surface asked, in km2.
    summed_bounds: List[float] = field(default_factory=list)
    summed_km2: float = 0.0
    asked_km2: float = 0.0
    size: str = ""
    attribution: str = ""
    note: str = ""
    arranged: str = ""
    requested_bbox: List[float] = field(default_factory=list)  # Work area in EPSG:4326.


@dataclass(frozen=True)
class OsmResult:
    """OpenStreetMap features added to the project: a layer per kind of geometry."""
    platform: str
    tags: List[str] = field(default_factory=list)
    # {"layer_id", "name", "geometry" (points, lines or polygons), "feature_count", "arranged", "fields"}, top first.
    layers: List[Dict[str, Any]] = field(default_factory=list)
    # The features of the layer when there is one; None for several: points, lines and polygons are not added up.
    feature_count: Optional[int] = None
    counts: str = ""
    crs_authid: str = ""
    attribution: str = ""
    note: str = ""
    requested_bbox: List[float] = field(default_factory=list)  # Bounds sent to Overpass in EPSG:4326.


@dataclass(frozen=True)
class ContourResult:
    """Contour lines drawn from a raster, added to the project as a line layer."""
    layer_id: str
    name: str
    source_layer: str = ""
    crs_authid: str = ""
    feature_count: int = 0
    interval: float = 0.0
    index_interval: Optional[float] = None
    index_count: int = 0
    # Closed contours too short to be kept: bumps of the size of a building.
    left_out: int = 0
    # The lowest and the highest level drawn.
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    fields: List[str] = field(default_factory=list)
    arranged: str = ""


@dataclass
class PlacesResult:
    """Places a geocoder answered with; each has name, label, kind, longitude, latitude, extent_wkt (EPSG:4326)."""
    platform: str
    query: str
    places: List[Dict[str, Any]] = field(default_factory=list)
    count: int = 0
