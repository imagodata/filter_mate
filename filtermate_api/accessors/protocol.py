"""
FilterMateAccessor: the operations the surfaces of the API need from FilterMate.

The plugin implements it on QGIS (``qgis.QGISFilterMateAccessor``); tests and a server started
without QGIS use ``memory.InMemoryAccessor``.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Protocol, runtime_checkable

from .results import (
    AddedServiceLayer,
    AlgorithmDescription,
    AlgorithmList,
    AlgorithmRun,
    Bookmarks,
    ContourResult,
    CrossFilterResult,
    EditResult,
    ElevationResult,
    Favorite,
    FeatureSample,
    FieldAdded,
    FieldValues,
    FilteredLayer,
    FilterPreview,
    FilterStatus,
    HistoryStep,
    IdentifyResult,
    JoinAdded,
    LabelsResult,
    LayerDetails,
    LayerRename,
    LayerStatistics,
    LayerSummary,
    LayerTreeChange,
    LayoutExport,
    LayoutResult,
    LocalCopyResult,
    MapContext,
    MapThemes,
    OpenDataResult,
    OperationResult,
    OsmResult,
    PlacesResult,
    PopulationResult,
    ProjectCrs,
    SegmentResult,
    SelectionResult,
    SimilarResult,
    DetectResult,
    StyleResult,
    ViewState,
)


@runtime_checkable
class FilterMateAccessor(Protocol):
    """The contract REST routes use to talk to the running FilterMate plugin."""

    def list_layers(self) -> List[LayerSummary]:
        """Return all vector layers visible to the current FilterMate session."""
        ...

    def layer_names(self) -> Dict[str, str]:
        """``{layer id: name}`` of every layer of the project, read without counting anything."""
        ...

    def describe_layer(self, layer: str) -> Optional[LayerDetails]:
        """Fields, bands or attributes of a layer (id or name), ``None`` when it does not resolve."""
        ...

    def field_values(self, layer: str, field_name: str, search: str = "", limit: int = 50) -> Optional[FieldValues]:
        """Distinct values of a vector field, ``None`` when the layer or the field does not resolve.

        Raises FilterRejected on a layer that cannot answer (not vector, web service).
        """
        ...

    def layer_statistics(self, layer: str, field_name: str = "", group_by: str = "", measure: str = "",
                         selected_only: bool = False, limit: int = 20) -> Optional[LayerStatistics]:
        """Statistics of a field or of the geometries, ``None`` when the layer or a field does not resolve.

        Raises FilterRejected on a layer that cannot answer (not vector, web service, too many features).
        """
        ...

    def sample_features(self, layer: str, limit: int = 5, fields: Optional[List[str]] = None, expression: str = "",
                        selected_only: bool = False, geometry: bool = False) -> Optional[FeatureSample]:
        """A few features with their attributes, ``None`` when the layer does not resolve.

        Raises FilterRejected on a layer that cannot answer, an unknown field or a bad expression.
        """
        ...

    def identify_at(self, x: float, y: float, crs: str = "", layers: Optional[List[str]] = None,
                    tolerance: Optional[float] = None, limit: int = 5) -> IdentifyResult:
        """Features and raster values at a point; raises FilterRejected on a bad point, CRS or layer."""
        ...

    def find_algorithms(self, query: str, limit: int = 20) -> AlgorithmList:
        """Processing algorithms the agent may run whose id, name, group or tags hold every word of ``query``."""
        ...

    def describe_algorithm(self, algorithm_id: str) -> AlgorithmDescription:
        """Parameters and outputs of an algorithm; raises FilterRejected when it is unknown or may not be run."""
        ...

    def run_algorithm(self, algorithm_id: str, parameters: Optional[Dict[str, Any]] = None,
                      names: Optional[Dict[str, str]] = None, share_values: bool = True,
                      agent_scripts_asked: bool = False) -> AlgorithmRun:
        """Run an algorithm on project layers, its layers added to the project; raises FilterRejected when refused.

        A script the agent wrote (or a model with such a step) is refused unless ``agent_scripts_asked``: only a caller
        whose policy asks the user before each run of one (the chat, the MCP server of the plugin) says so."""
        ...

    def set_layer_style(self, layer: str, mode: str, **options: Any) -> StyleResult:
        """Draw a layer anew (single, categorized, graduated, proportional, heatmap, pseudocolor...); raises
        FilterRejected when refused."""
        ...

    def set_labels(self, layer: str, field: str = "", enabled: bool = True, size: Optional[float] = None,
                   color: str = "", buffer: bool = True, expression: str = "",
                   visible_from_scale: Optional[float] = None, placement: str = "auto",
                   **options: Any) -> LabelsResult:
        """Label a vector layer with a field or an expression, or turn its labels off; raises FilterRejected when
        refused.

        ``options``: the look of the labels (visible_to_scale, background, background_opacity, callouts, font, bold,
        italic, wrap, priority, obstacle).
        """
        ...

    def update_features(self, layer: str, values: Optional[Dict[str, Any]] = None,
                        formulas: Optional[Dict[str, str]] = None, expression: str = "",
                        selected_only: bool = False) -> EditResult:
        """Set fields of chosen features in the edit buffer; raises FilterRejected when refused."""
        ...

    def delete_features(self, layer: str, expression: str = "", selected_only: bool = False) -> EditResult:
        """Delete chosen features in the edit buffer; raises FilterRejected when refused."""
        ...

    def add_features(self, layer: str, features: List[Dict[str, Any]], crs: str = "") -> EditResult:
        """Add features from WKT in the edit buffer; raises FilterRejected when refused."""
        ...

    def create_layout(self, name: str, **options: Any) -> LayoutResult:
        """A print layout of the map added to the project; raises FilterRejected when refused."""
        ...

    def export_layout(self, name: str, folder: str, file_format: str = "pdf", dpi: int = 150,
                      georeference: bool = True, atlas: bool = False, single_file: bool = True) -> LayoutExport:
        """Write a layout of the project into ``folder`` (resolved by the route): PDF, PNG, JPG, SVG or TIFF, its
        atlas one page per feature; raises FilterRejected."""
        ...

    def describe_layout(self, name: str = "") -> Dict[str, Any]:
        """A layout: its pages, items and atlas; without a name, the layouts and the templates."""
        ...

    def set_atlas(self, layout: str, **options: Any) -> Dict[str, Any]:
        """Turn the atlas of a layout on or off; raises FilterRejected when refused."""
        ...

    def edit_layout(self, layout: str, changes: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Change the items of a layout, all or none; raises FilterRejected when refused."""
        ...

    def set_project_crs(self, crs: str) -> ProjectCrs:
        """Set the CRS of the project and of the map; raises FilterRejected on an unknown CRS."""
        ...

    def design_style(self, layer: str, **options: Any) -> Dict[str, Any]:
        """Compose a style from a validated palette; raises FilterRejected when refused."""
        ...

    def list_palettes(self, role: str = "") -> Dict[str, Any]:
        """The palettes of a role, or all, and what the check of colours says of them."""
        ...

    def suggest_crs(self, layers: Optional[List[str]] = None, purpose: str = "general") -> Dict[str, Any]:
        """Projections for the data of ``layers`` and a purpose, best first; raises FilterRejected."""
        ...

    def make_cartogram(self, layer: str, field: str, kind: str = "contiguous", iterations: int = 8,
                       name: str = "") -> Dict[str, Any]:
        """A new layer whose areas show a field; raises FilterRejected when refused."""
        ...

    def add_field(self, layer: str, name: str, field_type: str = "text", length: int = 0,
                  formula: str = "") -> FieldAdded:
        """Add a field in the edit buffer, filled by ``formula`` when given; raises FilterRejected."""
        ...

    def join_layers(self, layer: str, join_layer: str, target_field: str, join_field: str,
                    fields: Optional[List[str]] = None, prefix: Optional[str] = None) -> JoinAdded:
        """Join ``join_layer`` to ``layer`` by a field; raises FilterRejected."""
        ...

    def list_style_presets(self, layer: str = "") -> Dict[str, Any]:
        """The official styles of data producers, or those that fit ``layer``; raises FilterRejected."""
        ...

    def apply_style_preset(self, layer: str, preset: str, variant: str = "",
                           all_scales: bool = False) -> Dict[str, Any]:
        """Draw ``layer`` in an official style; raises FilterRejected when it does not fit."""
        ...

    def set_form(self, layer: str, fields: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Set how fields show in the attribute form of ``layer``, all or none; raises FilterRejected."""
        ...

    def relations(self, action: str, **options: Any) -> Dict[str, Any]:
        """List, add or remove a relation of the project; raises FilterRejected."""
        ...

    def group_layers(self, layers: List[str], group: str = "", at_top: bool = True,
                     above: str = "", position: int = 0) -> LayerTreeChange:
        """Put layers in a group of the layer tree, made where missing, at a place of it (``position``, 1 is the first)
        or just above a layer; raises FilterRejected when none is found."""
        ...

    def rename_layer(self, layer: str, name: str, group: bool = False) -> LayerRename:
        """Give a layer (or with ``group`` a group) another name; raises FilterRejected on an unknown one."""
        ...

    def bookmark(self, action: str, name: str = "", extent_wkt: str = "", crs: str = "") -> Bookmarks:
        """List, add, zoom to or remove a spatial bookmark; raises FilterRejected on an unknown one."""
        ...

    def map_theme(self, action: str, name: str = "") -> MapThemes:
        """List, save, apply or remove a map theme; raises FilterRejected on an unknown theme."""
        ...

    def preview_filter(self, layer_name: str, expression: str) -> Optional[FilterPreview]:
        """Try ``expression`` without touching the layer, ``None`` when the layer does not resolve.

        Raises FilterRejected on a layer that cannot be tried (not vector, web service).
        """
        ...

    def map_context(self) -> MapContext:
        """CRS, extent, active layer and selections of the QGIS window, and the objects drawn in the dock."""
        ...

    def segment_objects(self, raster: str, guide_layer: str, selected_only: bool = True, limit: int = 50,
                        name: str = "") -> SegmentResult:
        """SAM draws on a raster one object per guide feature, as a new polygon layer.

        Raises FilterRejected on layers that do not fit, too many features, or SAM not installed.
        """
        ...

    def similar_objects(self, raster: str, example_layer: str = "", use_dock_object: bool = False,
                        extent_wkt: str = "", extent_crs: str = "", same_shape: bool = True,
                        name: str = "") -> SimilarResult:
        """SAM finds on a raster the objects that look like an example, as a new polygon layer.

        Raises FilterRejected on layers or an example that do not fit, an area too large, or SAM not installed.
        """
        ...

    def detect_objects(self, raster: str, classes: List[str], extent_wkt: str = "", extent_crs: str = "",
                       min_area: float = 20.0, name: str = "") -> DetectResult:
        """FLAIR finds on an orthophoto the objects of some classes of land cover, as a new polygon layer.

        Raises FilterRejected on a layer, a class or an area that does not fit, or the model not installed.
        """
        ...

    def zoom_to(self, layer: Optional[str] = None, extent_wkt: Optional[str] = None, crs: Optional[str] = None,
                selected_only: bool = False) -> ViewState:
        """Zoom the map; raises FilterRejected when there is no canvas or the target is empty."""
        ...

    def select_features(self, layer: str, expression: str = "", clear: bool = False, add: bool = False) -> SelectionResult:
        """Select by QGIS expression, or clear; raises FilterRejected on a bad layer or expression."""
        ...

    def set_layers_visibility(self, layers: List[str], visible: bool) -> OperationResult:
        """Check or uncheck layers in the layer tree."""
        ...

    def layer_options(self, layer: str) -> Dict[str, Any]:
        """What a layer shows in EXPLORING and how it filters, as FilterMate's panel holds it; FilterRejected
        without the panel or the layer."""
        ...

    def set_layer_options(self, layers: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Set the EXPLORING and FILTERING options of layers (``[{layer, exploring, filtering}]``), all or none."""
        ...

    def set_exploring(self, layer: str = "", tools: Optional[Dict[str, bool]] = None,
                      press: Optional[List[str]] = None, show: bool = False,
                      raster: Optional[Dict[str, Any]] = None,
                      point_cloud: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Drive FilterMate's EXPLORING panel as the user does: the layer it shows, the range of a raster
        (``raster``) or the classes or ranges of a point cloud (``point_cloud``), the buttons of its rail turned on or
        off (``tools``) or pressed (``press``), the panel opened in front (``show``); FilterRejected for what the
        panel refuses."""
        ...

    def export_options(self) -> Dict[str, Any]:
        """How the project exports from FilterMate's EXPORTING panel."""
        ...

    def set_export_options(self, changes: Dict[str, Any]) -> Dict[str, Any]:
        """Set export options of the project in FilterMate's EXPORTING panel, all or none."""
        ...

    def add_layer(self, source: str, name: str = "", kind: str = "vector",
                  fallback_from: Optional[Dict[str, Any]] = None) -> LayerSummary:
        """Add a layer from a file or a public https URL; raises FilterRejected on any other source."""
        ...

    def remove_layers(self, layers: List[str]) -> OperationResult:
        """Remove layers from the project."""
        ...

    def search_open_data(self, query: str, platform: str = "datagouv", limit: int = 10,
                         extra_domains: Optional[str] = None, area=None, resource_url: Optional[str] = None) -> OpenDataResult:
        """Datasets of an allowed platform; raises FilterRejected on a platform not allowed or unreachable."""
        ...

    def add_service_layer(self, platform: str, typename: str, name: str = "",
                          extra_domains: Optional[str] = None, area: Optional[str] = None,
                          filter: str = "", fallback_from: Optional[Dict[str, Any]] = None) -> AddedServiceLayer:
        """Add a layer of a WFS platform; raises FilterRejected when it does not offer it."""
        ...

    def add_basemap(self, platform: str, name: str = "", extra_domains: Optional[str] = None) -> LayerSummary:
        """Add a web basemap under the layers; raises FilterRejected when its server gives no tile."""
        ...

    def add_elevation(self, platform: str = "copernicus_dem", extent_wkt: str = "", crs: str = "",
                      resolution: Optional[float] = None, target_crs: str = "", name: str = "",
                      extra_domains: Optional[str] = None, area: Optional[str] = None) -> ElevationResult:
        """Add the elevation of an area as a raster layer; raises FilterRejected when it cannot be read."""
        ...

    def check_elevation(self, platform: str, extra_domains: Optional[str] = None) -> None:
        """Ask an elevation source for the start of a tile; raises FilterRejected when its server gives none."""
        ...

    def add_population(self, platform: str = "meta_population", extent_wkt: str = "", crs: str = "",
                       resolution: Optional[float] = None, name: str = "",
                       extra_domains: Optional[str] = None, area: Optional[str] = None) -> PopulationResult:
        """Add the people of an area as a raster of people per pixel; raises FilterRejected when it cannot be read."""
        ...

    def check_population(self, platform: str, extra_domains: Optional[str] = None) -> None:
        """Ask a population source for a few pixels; raises FilterRejected when its server gives none."""
        ...

    def add_osm_features(self, platform: str, tags: List[Dict[str, Any]], extent_wkt: str = "", crs: str = "",
                         geometry: str = "as_mapped", name: str = "",
                         extra_domains: Optional[str] = None, area: Optional[str] = None,
                         fallbacks: Optional[List[str]] = None) -> OsmResult:
        """Add the OpenStreetMap features that carry given tags in an area; raises FilterRejected when refused.

        ``fallbacks``: other Overpass servers the caller may be answered by when ``platform`` is busy."""
        ...

    def check_osm(self, platform: str, extra_domains: Optional[str] = None) -> None:
        """Ask an Overpass server for nothing at all; raises FilterRejected when it does not answer as one."""
        ...

    def contour_lines(self, layer: str, interval: float, index_interval: Optional[float] = None, band: int = 1,
                      name: str = "", min_length: Optional[float] = None, share_values: bool = True) -> ContourResult:
        """Draw the contour lines of a raster as a new line layer; raises FilterRejected when refused.
        ``share_values`` False: neither the answer nor a refusal tells a height of the raster."""
        ...

    def duplicate_layer(self, layer: str, name: str = "") -> LayerSummary:
        """Add a second layer on the same data, just above the first; raises FilterRejected on an unknown one."""
        ...

    def local_copy(self, layer: str, action: str = "copy", extent_wkt: str = "", crs: str = "",
                   area: Optional[str] = None) -> LocalCopyResult:
        """Copy a web service layer over the visible map (or ``extent_wkt``) to a file and read it, or with action
        back read its service again; raises FilterRejected when refused or failed."""
        ...

    def find_place(self, query: str, platform: str = "ign_geocoder", limit: int = 5,
                   extra_domains: Optional[str] = None) -> PlacesResult:
        """Places of an allowed geocoder; raises FilterRejected on one not allowed or unreachable."""
        ...

    def check_basemap(self, platform: str, extra_domains: Optional[str] = None) -> None:
        """Ask a basemap for one tile; raises FilterRejected when its server gives none."""
        ...

    def search_imagery(self, bbox: Optional[List[float]] = None, start: str = "", end: str = "", max_cloud: float = 20.0,
                       collections: Optional[List[str]] = None, limit: int = 5, platform: str = "earth_search",
                       extra_domains: Optional[str] = None, area: Optional[str] = None,
                       fallback_platform: str = "", verify_assets: Optional[List[str]] = None) -> OpenDataResult:
        """Scenes of a STAC catalog; raises FilterRejected on a catalog not allowed or unreachable."""
        ...

    def apply_filter(self, layer_name: str, expression: str, source: str) -> bool:
        """Apply ``expression`` to ``layer_name``. Returns success."""
        ...

    def get_active_filters(self) -> Dict[str, str]:
        """Return ``{layer_name: expression}`` for layers with active filters."""
        ...

    def get_filter_status(self) -> FilterStatus:
        """Return a snapshot of the session's current filter state."""
        ...

    def undo_filter(self) -> Optional[HistoryStep]:
        """Pop the last filter from the history stack. Returns the restored
        step (the state we just rolled back TO), or ``None`` when there is
        nothing to undo — the route maps that to a 409.
        """
        ...

    def redo_filter(self) -> Optional[HistoryStep]:
        """Re-apply the most recently undone step. ``None`` when the redo
        stack is empty.
        """
        ...

    def list_favorites(self) -> List[Favorite]:
        """Return the favorites known to the FilterMate session."""
        ...

    def apply_favorite(self, favorite_id: str) -> Optional[HistoryStep]:
        """Apply the favorite identified by ``favorite_id``. Returns the
        resulting step, or ``None`` when the id doesn't resolve.
        """
        ...

    def save_favorite(self, name: str, description: str = "") -> Favorite:
        """Keep the current filter state as a favorite called ``name``.

        Raises :class:`FavoriteNameTakenError` when a favorite already
        holds the name, :class:`NoActiveFilterError` when no layer is
        filtered. A save persists: undoing the filters later does not
        drop the favorite kept.
        """
        ...

    def cross_filter(self, source_layer: str, target_layers: List[str], predicates: List[str],
                     buffer: float = 0.0, coverage_min: float = 0.0, operator: Optional[str] = None,
                     selected_only: bool = True, raster_selection: Optional[Dict] = None,
                     point_cloud_criteria: Optional[Dict] = None,
                     filter_source: bool = False, centroid_targets: Optional[List[str]] = None) -> Optional[CrossFilterResult]:
        """Filter vector / raster / point cloud ``target_layers`` by a selection on
        ``source_layer`` of any kind: selected features (vector), pixels of
        ``raster_selection`` (raster), points of ``point_cloud_criteria`` (point
        cloud). ``None`` when the source does not resolve (route: 404).
        """
        ...

    def cross_filter_by_geometry(self, wkt: str, crs: str, target_layers: List[str], predicates: List[str],
                                 buffer: float = 0.0, coverage_min: float = 0.0,
                                 operator: Optional[str] = None) -> CrossFilterResult:
        """Filter ``target_layers`` by a WKT geometry expressed in ``crs`` (``EPSG:2154``)."""
        ...

    def filter_point_clouds(self, layers: List[str], criteria: Dict,
                            operator: Optional[str] = None) -> OperationResult:
        """Apply the same point cloud criteria to several point cloud layers."""
        ...

    def clear_filters(self, layers: List[str]) -> OperationResult:
        """Put layers of any kind back on their original source, with no filter."""
        ...

    def export_layers(self, layers: List[str], folder: str, vector_format: str, raster_format: str,
                      point_cloud_format: str, crs: Optional[str] = None, styles: str = "none",
                      single_file: bool = False, zip_archive: bool = False,
                      package_name: str = "export") -> OperationResult:
        """Write the layers as filtered now into ``folder`` (already resolved by the route): one file each, with a
        style file beside when ``styles`` is qml or sld; the vector layers in one GeoPackage (``single_file``);
        everything in one zip (``zip_archive``), never overwritten. ``package_name`` names the zip and the
        GeoPackage."""
        ...

    def get_filter_state(self) -> List[FilteredLayer]:
        """Every layer FilterMate currently filters."""
        ...
